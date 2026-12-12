"""
04c_search_results.py — Turn the 04b_search.js exports into search metrics, answers and maps.

Inputs (same folder):
  search_candidates_*.csv            one or more exports from 04b_search.js (any seeds / batches)
  search_points.csv                  from 04a_search_points.py
  gateway_labels_2026-11-02.csv      for the found gateway location (gw_lat / gw_lon)

Two rankings of the candidates in each circle are compared:
  presence      = max gateway probability in the blob
  presence+new  = presence x embedding change since BASE_YEAR (the "recently built" filter)
  presence+size, presence+size+new = the same, also x log(1 + blob size in pixels)

Outputs:
  search_metrics.csv    held-out test numbers per ranking (mean and range over seeds)
  search_answers.csv    per search point: gateway at the claimed spot? best candidate, distance, score
  search_maps.png       candidate maps for circles with no confirmed gateway
"""

import glob

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

LABELS_CSV = "data/labels/gateway_labels_2026-11-02.csv"
POINTS_CSV = "results/search_points.csv"
CLAIM_T = 0.3  # "gateway at the claimed spot" if max probability within CLAIM_M (set in 04b) >= this
CHANGE_MIN = 0.1  # with the change filter, the claimed spot must also have changed this much
# (first run: true gateway blobs changed by a median 0.12, false blobs 0.05; 0.2 rejected real gateways)
CHANGE_SWEEP = [0.0, 0.05, 0.1, 0.15, 0.2]
MAX_MAPS = 24


def _new(c):
    return c["change_mean"].clip(lower=0).fillna(0)


def _size(c):
    # log so a 100-pixel blob doesn't swamp everything; true blobs ~36 px, false ~9 px in the first run
    return np.log1p(c["n_pix"].fillna(1))


SCORES = {
    "presence": lambda c: c["prob_max"],
    "presence+new": lambda c: c["prob_max"] * _new(c),
    "presence+size": lambda c: c["prob_max"] * _size(c),
    "presence+size+new": lambda c: c["prob_max"] * _size(c) * _new(c),
}
BEST_SCORE = "presence+size+new"  # ranking used for search_answers.csv and the maps
# (size alone favours huge old blobs, e.g. fields and big buildings; it only helps combined with change)


def haversine_m(lat1, lon1, lat2, lon2):
    r = np.pi / 180
    h = (np.sin((lat2 - lat1) * r / 2) ** 2
         + np.cos(lat1 * r) * np.cos(lat2 * r) * np.sin((lon2 - lon1) * r / 2) ** 2)
    return 2 * 6371000 * np.arcsin(np.sqrt(h))


# ---------------- load ----------------
files = sorted(glob.glob("data/gee_exports/search_candidates_*.csv"))
if not files:
    raise SystemExit("No search_candidates_*.csv found. Run 04b_search.js and download its exports here.")
raw = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
points = pd.read_csv(POINTS_CSV)
labels = pd.read_csv(LABELS_CSV)[["site_uid", "gw_lat", "gw_lon"]]

CIRCLE_COLS = ["point_id", "site_uid", "center_source", "has_truth", "seed", "fold", "claim_prob_max",
               "claim_change_max", "n_candidates", "own_in_circle", "own_dist_m"]
circles = raw.loc[raw["row_type"] == "circle", CIRCLE_COLS].drop_duplicates(["point_id", "seed"])
cands = raw[raw["row_type"] == "candidate"].copy()
cands = cands.merge(labels, on="site_uid", how="left")
cands["dist_to_gw_m"] = haversine_m(cands["cand_lat"], cands["cand_lon"], cands["gw_lat"], cands["gw_lon"])
for name, f in SCORES.items():
    cands[name] = f(cands)
print(f"Read {len(files)} file(s): {circles['point_id'].nunique()} circles, seeds {sorted(circles['seed'].unique().tolist())}, "
      f"{len(cands)} candidate rows")


def ranked(score):
    """Candidates with a 1-based rank within each (point, seed) by `score`."""
    c = cands.sort_values(score, ascending=False).copy()
    c["rank"] = c.groupby(["point_id", "seed"]).cumcount() + 1
    return c


# ---------------- held-out test on known gateways ----------------
# Two test sets, both never seen by the classifier that searched them:
#   polygon   sites with a drawn polygon (held out by fold); a hit = blob touches that polygon
#   point     sites labeled "here" with a clicked location but no polygon (never in training at all);
#             a hit = blob centroid within POINT_HIT_M of the clicked gateway location
# Negative controls: polygon sites searched around the far-off tracker point (polygon not in circle).
POINT_HIT_M = 60
verdicts = points.drop_duplicates("site_uid").set_index("site_uid")["verdict"]
circles["verdict"] = circles["site_uid"].map(verdicts)
circles["test_set"] = np.select(
    [(circles["has_truth"] == 1) & (circles["own_in_circle"] > 0),
     (circles["has_truth"] == 0) & (circles["verdict"] == "here") & (circles["center_source"] != "tracker"),
     (circles["has_truth"] == 1) & (circles["own_in_circle"] == 0)],
    ["polygon", "point", "neg_control"], default="")
cands = cands.merge(circles[["point_id", "seed", "test_set"]], on=["point_id", "seed"], how="left")
CLICK_TOL_M = 20  # a blob counts if your click is inside it or within this distance (click / pixel slop)
has_exact = "click_dist_m" in cands and cands.loc[cands["test_set"] == "point", "click_dist_m"].notna().all()
if has_exact:
    point_hit = cands["click_dist_m"].between(0, CLICK_TOL_M)
    print(f"Point test set: hit = your click is inside the blob (within {CLICK_TOL_M} m)")
else:
    if "click_dist_m" in cands:
        print("WARNING: some exports have click_dist_m and some don't; move the old search_candidates "
              "files out of this folder. Falling back to the blob-centre rule.")
    point_hit = cands["dist_to_gw_m"] <= POINT_HIT_M
    print(f"Point test set: hit = blob centre within {POINT_HIT_M} m of your click "
          "(old exports; undercounts large blobs; rerun 04b for the exact check)")
cands["is_true"] = np.where(cands["test_set"] == "point", point_hit, cands["hits_own"] > 0)

metric_rows = []
for score in SCORES:
    c = ranked(score)
    for test_set in ["polygon", "point"]:
        per_seed = []
        for seed, tc in circles[circles["test_set"] == test_set].groupby("seed"):
            cc = c[c["seed"] == seed]
            ids = tc["point_id"]
            r = cc[cc["is_true"]].groupby("point_id")["rank"].min().reindex(ids)
            top = cc[cc["rank"] == 1].set_index("point_id").reindex(ids)
            n_true_blobs = cc[cc["is_true"]].groupby("point_id").size().reindex(ids).fillna(0)
            false_per_circle = (tc.set_index("point_id")["n_candidates"] - n_true_blobs).clip(lower=0)
            negc = circles[(circles["test_set"] == "neg_control") & (circles["seed"] == seed)]
            per_seed.append({
                "circles": len(ids),
                "top1": (r == 1).mean(),
                "top3": (r <= 3).mean(),
                "found_any_rank": r.notna().mean(),
                "top_cand_dist_m_median": top["dist_to_gw_m"].median(),
                "false_cands_per_circle_median": false_per_circle.median(),
                "false_cands_per_circle_mean": false_per_circle.mean(),
                "neg_control_circles": len(negc),
                "neg_control_any_candidate": (negc["n_candidates"] > 0).mean() if len(negc) else np.nan,
            })
        ps = pd.DataFrame(per_seed)
        for col in ps.columns:
            metric_rows.append({"test_set": test_set, "ranking": score, "metric": col, "mean": ps[col].mean(),
                                "min": ps[col].min(), "max": ps[col].max()})
metrics = pd.DataFrame(metric_rows)
metrics.round(3).to_csv("results/search_metrics.csv", index=False)

ORDER = ["circles", "top1", "top3", "found_any_rank", "top_cand_dist_m_median",
         "false_cands_per_circle_median", "false_cands_per_circle_mean",
         "neg_control_circles", "neg_control_any_candidate"]
for test_set, m in metrics.groupby("test_set", sort=False):
    print(f"\nHELD-OUT SEARCH, {test_set.upper()} TEST SET (mean over seeds; range in brackets)")
    wide = m.assign(txt=lambda m: m["mean"].round(2).astype(str) + " [" + m["min"].round(2).astype(str)
                    + "–" + m["max"].round(2).astype(str) + "]").pivot(index="metric", columns="ranking", values="txt")
    print(wide.reindex(ORDER).to_string())

# ---------------- "is there a gateway at the claimed spot?" vs the hand labels ----------------
listed = circles[circles["center_source"].isin(["fcc", "osm"])].copy()
listed["claim_presence"] = listed["claim_prob_max"] >= CLAIM_T
listed["claim_presence+new"] = listed["claim_presence"] & (listed["claim_change_max"] >= CHANGE_MIN)
print(f"\nCLAIMED SPOT (prob >= {CLAIM_T}, change >= {CHANGE_MIN} for +new) vs hand-labeled verdict "
      "(share of circles called 'gateway here', all seeds pooled)")
print(listed.groupby(listed["verdict"].fillna("unlabeled"))[["claim_presence", "claim_presence+new"]]
      .agg(["mean", "size"]).round(2).to_string())

# How the change cutoff trades off: a useful cutoff keeps "here" high while dropping "none".
lab = listed[listed["verdict"].isin(["here", "none"])]
sweep = pd.DataFrame({
    f"change>={t}": lab.assign(x=(lab["claim_prob_max"] >= CLAIM_T) & (lab["claim_change_max"] >= t))
                       .groupby("verdict")["x"].mean()
    for t in CHANGE_SWEEP}).T
sweep["gap"] = sweep["here"] - sweep["none"]
print(f"\nCHANGE CUTOFF SWEEP at the claimed spot (share called 'gateway here', prob >= {CLAIM_T})")
print(sweep.round(2).to_string())

# ---------------- answers per search point ----------------
best = ranked(BEST_SCORE)
best = best[best["rank"] == 1].rename(columns={BEST_SCORE: "score"})
ans = circles.merge(best[["point_id", "seed", "cand_lat", "cand_lon", "dist_m", "prob_max", "change_mean",
                          "score", "n_pix"]], on=["point_id", "seed"], how="left")
agg = ans.groupby("point_id").agg(
    seeds=("seed", "nunique"),
    claim_prob_max=("claim_prob_max", "median"),
    claim_change_max=("claim_change_max", "median"),
    n_candidates=("n_candidates", "median"),
    best_lat=("cand_lat", "median"), best_lon=("cand_lon", "median"),
    best_dist_m=("dist_m", "median"), best_prob=("prob_max", "median"),
    best_change=("change_mean", "median"), best_n_pix=("n_pix", "median"), best_score=("score", "median"),
    best_dist_spread_m=("dist_m", lambda d: d.max() - d.min()),  # large = seeds disagree on the best spot
)
out = points.merge(agg, left_on="point_id", right_index=True, how="inner")
out["gateway_at_claim"] = (out["claim_prob_max"] >= CLAIM_T) & (out["claim_change_max"] >= CHANGE_MIN)
out = out.sort_values(["has_truth", "best_score"], ascending=[True, False])
out.round(4).to_csv("results/search_answers.csv", index=False)
unk = out[out["has_truth"] == 0]
print(f"\nSITES WITHOUT A POLYGON (best candidate by {BEST_SCORE}): {len(unk)} circles; "
      f"gateway at claimed spot: {int(unk['gateway_at_claim'].sum())}")
print(unk.head(15)[["name", "center_source", "verdict", "claim_prob_max", "best_dist_m", "best_prob",
                    "best_n_pix", "best_change", "n_candidates"]].round(2).to_string(index=False))

# ---------------- maps for circles with no confirmed gateway ----------------
show = out[(out["has_truth"] == 0) & (out["verdict"] != "here")].head(MAX_MAPS)
if len(show):
    ncol = 4
    nrow = int(np.ceil(len(show) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(3.6 * ncol, 3.6 * nrow), squeeze=False,
                             layout="constrained")
    first_seed = cands.groupby("point_id")["seed"].min()
    for ax, (_, p) in zip(axes.flat, show.iterrows()):
        c = cands[(cands["point_id"] == p["point_id"]) & (cands["seed"] == first_seed.get(p["point_id"]))]
        east = (c["cand_lon"] - p["lon"]) * 111320 * np.cos(np.radians(p["lat"]))
        north = (c["cand_lat"] - p["lat"]) * 110540
        sc = ax.scatter(east, north, s=8 + 4 * c["n_pix"].clip(upper=40), c=c[BEST_SCORE],
                        cmap="viridis", vmin=0, vmax=cands[BEST_SCORE].quantile(0.95), edgecolor="k", lw=0.3)
        r = p["radius_m"]
        ax.add_patch(plt.Circle((0, 0), r, fill=False, color="grey", lw=0.8))
        ax.add_patch(plt.Circle((0, 0), 150, fill=False, color="grey", lw=0.8, ls="--"))
        ax.plot(0, 0, "r+", ms=10)
        ax.set_xlim(-r * 1.05, r * 1.05); ax.set_ylim(-r * 1.05, r * 1.05); ax.set_aspect("equal")
        ax.set_title(f"{str(p['name'])[:24]} ({p['center_source']}, {p['verdict']})", fontsize=8)
        ax.tick_params(labelsize=6)
    for ax in axes.flat[len(show):]:
        ax.axis("off")
    fig.colorbar(sc, ax=axes, shrink=0.6, label=f"{BEST_SCORE} score")
    fig.suptitle("Candidates around listed points with no confirmed gateway (red + = listed point, "
                 "dashed = 150 m, metres east/north; first seed)", fontsize=10)
    fig.savefig("figures/search_maps.png", dpi=130, bbox_inches="tight")

print("\nWrote search_metrics.csv, search_answers.csv" + (", search_maps.png" if len(show) else ""))
