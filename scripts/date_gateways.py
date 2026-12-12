"""
date_gateways.py — Estimate when each Starlink gateway polygon was built, and cross-check.

Inputs (put them in the same folder as this script, or edit the paths below):
  sentinel_in_vs_ring_quarterly.csv   from 03_sentinel.js   (Tasks -> RUN -> Google Drive)
  emb_change_timing.csv               from 02c_build_year.js
  naip_check.csv                      from 01_naip_check.js
  gateway_polygons.csv                the table you uploaded to GEE (for polygon size)

What it does, per polygon:
  1. contrast = inside - ring for each Sentinel signal (removes seasons / regional effects)
  2. finds the quarter with the biggest sustained step (mean of the 4 quarters after
     minus the 4 before), in the expected direction:
        NDVI down (vegetation cleared), VIS_BRIGHT up (gravel pad), VV up (metal / antennas)
  3. clearing date = earliest of the NDVI / brightness steps; equipment date = the VV step
  4. compares with the embedding build year and the NAIP dates, and flags disagreements

Outputs:
  build_dates.csv          one row per polygon, dates + checks
  build_timeline.png       when gateways were built (clearing dates)
  flagged_sites.png        contrast time series for polygons that need a manual look

Requires: pandas, numpy, matplotlib   (shapely + pyproj optional, for polygon area)
"""

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# ---------------- settings ----------------
SENTINEL_CSV = "data/gee_exports/sentinel_in_vs_ring_quarterly.csv"
EMB_CSV = "data/gee_exports/emb_change_timing.csv"
NAIP_CSV = "data/gee_exports/naip_check.csv"
POLY_CSV = "data/labels/gateway_polygons.csv"

WINDOW = 4  # quarters averaged on each side of a candidate step (4 = one full year)
MIN_VALID = 3  # need at least this many non-missing quarters on each side
# signal: (direction, minimum step size, units)
SIGNALS = {
    "NDVI": (-1, 0.15, "NDVI"),
    "VIS_BRIGHT": (+1, 0.02, "reflectance"),
    "VV": (+1, 2.0, "dB"),
}
NOISE_Z = 2.0  # step must also be this many std devs of the pre-step contrast
EMB_AGREE_YEARS = 1  # embedding year within this many years of Sentinel = agree
EMB_MIN_DROP = 0.05  # embedding local drop weaker than this = "no clear embedding change"

# Sites the 02b classifier missed in every seed (paste from 02b output if it changes).
MISSED_SITES = {
    "Adelanto, CA", "Kalama, WA", "Slope County Gateway", 'The "Vandenberg AFB" Gateway',
    "Toa Baja PR Gateway", "Colburn, ID", "Limestone, ME", "The Florida Keys GW",
    "Frederick, MD", "Nome, AK", "Norcross, GA", "Te Hana, NZ",
}


# ---------------- helpers ----------------
def find_step(series, direction, min_step):
    """series: pd.Series of contrast values indexed by quarter start (sorted, may contain NaN).
    Returns (date, step, z) of the best sustained step in `direction`, or (None, best_step, z)."""
    vals = series.values
    best = (None, 0.0, 0.0)
    for i in range(WINDOW, len(vals) - WINDOW + 1):
        before = vals[i - WINDOW:i]
        after = vals[i:i + WINDOW]
        before, after = before[~np.isnan(before)], after[~np.isnan(after)]
        if len(before) < MIN_VALID or len(after) < MIN_VALID:
            continue
        step = direction * (after.mean() - before.mean())
        if step > best[1]:
            pre = vals[:i][~np.isnan(vals[:i])]
            noise = pre.std() if len(pre) >= 4 else before.std()
            z = step / noise if noise > 0 else np.inf
            best = (series.index[i], step, z)
    date, step, z = best
    if date is None or step < min_step or z < NOISE_Z:
        return None, step, z
    return date, step, z


def quarter_label(ts):
    return None if ts is None or pd.isna(ts) else f"{ts.year}Q{(ts.month - 1) // 3 + 1}"


def polygon_areas(path):
    try:
        from shapely import wkt
        from shapely.ops import transform
        import pyproj
    except ImportError:
        return {}
    out = {}
    for _, r in pd.read_csv(path).iterrows():
        g = wkt.loads(r["geometry"])
        c = g.centroid
        crs = pyproj.CRS.from_dict({"proj": "aea", "lat_1": c.y - 1, "lat_2": c.y + 1,
                                    "lat_0": c.y, "lon_0": c.x})
        t = pyproj.Transformer.from_crs(4326, crs, always_xy=True).transform
        out[r["poly_id"]] = transform(t, g).area
    return out


# ---------------- load ----------------
sen = pd.read_csv(SENTINEL_CSV)
sen["period_start"] = pd.to_datetime(sen["period_start"])
for s in SIGNALS:
    sen[f"c_{s}"] = sen[f"in_{s}"] - sen[f"ring_{s}"]

polys = pd.read_csv(POLY_CSV)
naip = pd.read_csv(NAIP_CSV)
emb = pd.read_csv(EMB_CSV)
areas = polygon_areas(POLY_CSV)

# ---------------- per-polygon dating ----------------
rows = []
for pid, d in sen.sort_values("period_start").groupby("poly_id"):
    row = {"poly_id": pid, "name": d["name"].iloc[0]}
    for s, (direction, min_step, _) in SIGNALS.items():
        series = d.set_index("period_start")[f"c_{s}"]
        date, step, z = find_step(series, direction, min_step)
        row[f"{s}_date"] = date
        row[f"{s}_step"] = round(step, 3)
        row[f"{s}_z"] = round(z, 1) if np.isfinite(z) else None
    clearing = [row[f"{s}_date"] for s in ("NDVI", "VIS_BRIGHT") if row[f"{s}_date"] is not None]
    row["clearing_date"] = min(clearing) if clearing else None
    row["equipment_date"] = row["VV_date"]
    rows.append(row)
res = pd.DataFrame(rows)

# ---------------- merge other sources ----------------
res = res.merge(polys[["poly_id", "site_uid", "gw_lat", "gw_lon"]], on="poly_id", how="left")
res = res.merge(naip[["poly_id", "in_naip", "naip_date", "gee_naip_n", "gee_naip_latest"]],
                on="poly_id", how="left")
res = res.merge(emb[["poly_id", "est_build_year", "est_local_drop"]], on="poly_id", how="left")
res["area_m2"] = res["poly_id"].map(areas).round()
res["classifier_missed"] = res["name"].isin(MISSED_SITES)

res["naip_date"] = pd.to_datetime(res["naip_date"], errors="coerce")
res["gee_naip_latest"] = pd.to_datetime(res["gee_naip_latest"], errors="coerce")
res.loc[res["gee_naip_n"].fillna(0) == 0, "gee_naip_latest"] = pd.NaT

# Best single date: Sentinel clearing if found, else equipment.
res["best_date"] = res["clearing_date"].where(res["clearing_date"].notna(), res["equipment_date"])
res["best_date"] = pd.to_datetime(res["best_date"])
res["construction_lag_q"] = (
    (pd.to_datetime(res["equipment_date"]) - pd.to_datetime(res["clearing_date"])).dt.days / 91.3
).round(1)

# ---------------- checks ----------------
def checks(r):
    flags = []
    bd = r["best_date"]
    if pd.isna(bd):
        flags.append("no clear Sentinel change (built before record? desert? tiny?)")
    else:
        # A quarterly composite is dated by its START, so allow one quarter of slack.
        if r["in_naip"] == 1 and pd.notna(r["naip_date"]) and bd > r["naip_date"] + pd.Timedelta(days=92):
            flags.append("visible in NAIP but Sentinel change is later")
        if r["in_naip"] == 0 and pd.notna(r["gee_naip_latest"]) and bd + pd.Timedelta(days=92) < r["gee_naip_latest"]:
            flags.append("not visible in latest NAIP but Sentinel change is earlier")
    if pd.notna(r["est_local_drop"]) and -r["est_local_drop"] >= EMB_MIN_DROP and pd.notna(bd):
        if abs(int(r["est_build_year"]) - bd.year) > EMB_AGREE_YEARS:
            flags.append("embedding year disagrees")
    return "; ".join(flags)

res["flags"] = res.apply(checks, axis=1)
res["emb_agrees"] = np.where(
    res["best_date"].notna() & res["est_build_year"].notna() & (-res["est_local_drop"] >= EMB_MIN_DROP),
    (res["est_build_year"] - res["best_date"].dt.year).abs() <= EMB_AGREE_YEARS, np.nan)

out = res.copy()
for c in ["NDVI_date", "VIS_BRIGHT_date", "VV_date", "clearing_date", "equipment_date", "best_date"]:
    out[c.replace("_date", "_quarter")] = pd.to_datetime(out[c]).map(quarter_label)
keep = ["poly_id", "site_uid", "name", "gw_lat", "gw_lon", "area_m2", "in_naip", "naip_date",
        "gee_naip_latest", "clearing_quarter", "equipment_quarter", "construction_lag_q",
        "NDVI_quarter", "NDVI_step", "VIS_BRIGHT_quarter", "VIS_BRIGHT_step", "VV_quarter", "VV_step",
        "est_build_year", "est_local_drop", "emb_agrees", "classifier_missed", "flags"]
out[keep].sort_values(["flags", "name"]).to_csv("results/build_dates.csv", index=False)

# ---------------- summary ----------------
n = len(res)
dated = res["best_date"].notna().sum()
print(f"Polygons: {n}   dated by Sentinel: {dated}   no clear change: {n - dated}")
print(f"  with clearing date: {res['clearing_date'].notna().sum()}   "
      f"with radar (equipment) date: {res['equipment_date'].notna().sum()}")
lag = res["construction_lag_q"].dropna()
if len(lag):
    print(f"  clearing -> radar jump: median {lag.median():.1f} quarters (n={len(lag)})")
ea = res["emb_agrees"].dropna()
if len(ea):
    print(f"  embedding year within ±{EMB_AGREE_YEARS} yr of Sentinel: {int(ea.sum())}/{len(ea)}")
nn = res[res["in_naip"] == 1]
ok = nn[nn["best_date"].notna() & ~nn["flags"].str.contains("later")]
print(f"  NAIP-visible polygons consistent with Sentinel date: {len(ok)}/{nn['best_date'].notna().sum()}")
nv = res[(res["in_naip"] == 0) & res["gee_naip_latest"].notna()]
ok2 = nv[nv["best_date"].notna() & ~nv["flags"].str.contains("earlier")]
print(f"  not-in-NAIP polygons dated after latest NAIP: {len(ok2)}/{nv['best_date'].notna().sum()}")
print(f"  flagged for manual review: {(res['flags'] != '').sum()}")

missed = res[res["classifier_missed"]]
if len(missed):
    print("\nClassifier-missed sites vs the rest:")
    print(f"  median area: missed {missed['area_m2'].median():.0f} m²  vs  others "
          f"{res.loc[~res['classifier_missed'], 'area_m2'].median():.0f} m²")
    recent = missed["best_date"].dt.year >= 2024
    print(f"  missed sites dated 2024 or later (may postdate the embedding): {int(recent.sum())}/{len(missed)}")

# ---------------- figures ----------------
d = res[res["best_date"].notna()].copy()
if len(d):
    d["q"] = d["best_date"].dt.to_period("Q").dt.start_time
    counts = d.groupby(["q", d["in_naip"].fillna(0).astype(int)]).size().unstack(fill_value=0)
    counts = counts.reindex(columns=[1, 0], fill_value=0)
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.bar(counts.index, counts[1], width=80, label="visible in NAIP 2021–23")
    ax.bar(counts.index, counts[0], width=80, bottom=counts[1], label="not visible in NAIP / outside US")
    ax.set_ylabel("polygons")
    ax.set_title("Estimated Starlink gateway construction (Sentinel step date, by quarter)")
    ax.legend()
    fig.tight_layout()
    fig.savefig("figures/build_timeline.png", dpi=150)

flagged = res[res["flags"] != ""].head(20)
if len(flagged):
    cols = 4
    nrows = int(np.ceil(len(flagged) / cols))
    fig, axes = plt.subplots(nrows, cols, figsize=(4 * cols, 2.6 * nrows), squeeze=False)
    for ax, (_, r) in zip(axes.flat, flagged.iterrows()):
        s = sen[sen["poly_id"] == r["poly_id"]].sort_values("period_start")
        ax.plot(s["period_start"], s["c_NDVI"], ".-", lw=0.8, label="NDVI in−ring")
        ax2 = ax.twinx()
        ax2.plot(s["period_start"], s["c_VV"], ".-", lw=0.8, color="tab:red", label="VV in−ring (dB)")
        for col, color in [("clearing_date", "green"), ("equipment_date", "red"), ("naip_date", "black")]:
            if pd.notna(r[col]):
                ax.axvline(pd.to_datetime(r[col]), color=color, ls="--", lw=1)
        ax.set_title(r["name"][:30], fontsize=9)
        ax.tick_params(labelsize=7)
        ax2.tick_params(labelsize=7)
    for ax in axes.flat[len(flagged):]:
        ax.axis("off")
    fig.suptitle("Flagged polygons — blue: NDVI contrast, red: VV contrast; "
                 "dashed: green clearing, red equipment, black NAIP date", fontsize=10)
    fig.tight_layout()
    fig.savefig("figures/flagged_sites.png", dpi=130)

print("\nWrote build_dates.csv, build_timeline.png" + (", flagged_sites.png" if len(flagged) else ""))
