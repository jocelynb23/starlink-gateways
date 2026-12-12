"""
06_fcc_calibrate.py — Use FCC filing dates to measure, tune and constrain the Sentinel dating.

Inputs (same folder):
  sentinel_in_vs_ring_quarterly.csv   from 03_sentinel.js
  build_dates.csv                     from date_gateways.py (for gw_lat / gw_lon)
  data/fcc/locations.csv               from fcc_starlink_gateways.py

FCC reference per polygon (nearest FCC station within MATCH_M):
  filed   = first_filed   (license application)
  anchor  = first_sta, else first_granted   ("ready to operate" by)
  window  = [filed - LEAD_MONTHS, anchor + LAG_MONTHS]   paperwork-consistent build window

Three questions:
  1. MEASURE  How far are the current Sentinel dates (date_gateways.py settings) from the FCC
              dates? -> an empirical error bar that also applies to sites with no FCC data.
  2. TUNE     Which thresholds / date rule agree best with FCC? Chosen by 5-fold cross-validation
              over sites, so the reported score is out-of-sample.
  3. WINDOW   If the step search is limited to the FCC window (only possible where FCC data
              exists), how many sites get a date, and how tight is it?

Outputs:
  fcc_calibration.csv          per polygon: FCC dates, current / tuned / windowed dates and errors
  fcc_calibration_summary.csv  one row per method: coverage, in-window share, error quantiles
  fcc_error_hist.png           error distribution (Sentinel date - FCC anchor), current vs FCC-windowed
"""

import itertools

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SENTINEL_CSV = "data/gee_exports/sentinel_in_vs_ring_quarterly.csv"
BUILD_CSV = "results/build_dates.csv"
FCC_CSV = "data/fcc/locations.csv"
MATCH_M = 1000
LEAD_MONTHS = 12     # a pad is rarely cleared more than a year before the license application
LAG_MONTHS = 6       # ... and should show up within ~two quarters after the "ready" paperwork
NEAR_MONTHS = 4.5    # ±1 quarter, plus slack because quarters are dated by their middle
WINDOW = 4
MIN_VALID = 3
DIRECTION = {"NDVI": -1, "VIS_BRIGHT": +1, "VV": +1}
CURRENT = {"NDVI": 0.15, "VIS_BRIGHT": 0.02, "VV": 2.0, "z": 2.0, "rule": "clearing_first"}
GRID = {
    "NDVI": [0.10, 0.15, 0.20],
    "VIS_BRIGHT": [0.01, 0.02, 0.03],
    "VV": [1.0, 2.0, 3.0],
    "z": [1.5, 2.0, 3.0],
    "rule": ["clearing_first", "radar_first", "radar_only"],
}
FOLDS = 5
SEED = 0


def haversine_m(lat1, lon1, lat2, lon2):
    r = np.pi / 180
    h = (np.sin((lat2 - lat1) * r / 2) ** 2
         + np.cos(lat1 * r) * np.cos(lat2 * r) * np.sin((lon2 - lon1) * r / 2) ** 2)
    return 2 * 6371000 * np.arcsin(np.sqrt(h))


def candidate_steps(series, direction):
    """All candidate steps: list of (date, step, z), same arithmetic as date_gateways.find_step."""
    vals, idx = series.values, series.index
    out = []
    for i in range(WINDOW, len(vals) - WINDOW + 1):
        before, after = vals[i - WINDOW:i], vals[i:i + WINDOW]
        before, after = before[~np.isnan(before)], after[~np.isnan(after)]
        if len(before) < MIN_VALID or len(after) < MIN_VALID:
            continue
        step = direction * (after.mean() - before.mean())
        pre = vals[:i][~np.isnan(vals[:i])]
        noise = pre.std() if len(pre) >= 4 else before.std()
        z = step / noise if noise > 0 else np.inf
        out.append((idx[i], step, z))
    return out


def pick(cands, min_step, z_min, lo=None, hi=None, earliest=False):
    """Largest step (optionally inside [lo, hi]); None unless it passes both thresholds.
    earliest=True instead takes the earliest step that passes both thresholds, so a later
    expansion or unrelated change can't outrank the original build."""
    if earliest:
        ok = [(d, s, z) for d, s, z in cands
              if s >= min_step and z >= z_min and (lo is None or lo <= d <= hi)]
        if not ok:
            return None
        # a step's 4-quarter windows overlap its neighbours; take the strongest within a year
        first = ok[0][0]
        near = [c for c in ok if c[0] <= first + pd.Timedelta(days=366)]
        return max(near, key=lambda c: c[1])[0]
    best = None
    for date, step, z in cands:
        if lo is not None and not (lo <= date <= hi):
            continue
        if best is None or step > best[1]:
            best = (date, step, z)
    if best is None or best[1] < min_step or best[2] < z_min:
        return None
    return best[0]


def site_date(c, p, lo=None, hi=None):
    """One construction date for a site under parameters p."""
    d = {s: pick(c[s], p[s], p["z"], lo, hi, p.get("earliest", False)) for s in DIRECTION}
    clearing = min([x for x in (d["NDVI"], d["VIS_BRIGHT"]) if x is not None], default=None)
    radar = d["VV"]
    if p["rule"] == "radar_only":
        return radar
    if p["rule"] == "radar_first":
        return radar if radar is not None else clearing
    return clearing if clearing is not None else radar


def mid(ts):
    """Quarter start -> quarter middle, so errors aren't biased by the start-dating."""
    return None if ts is None else ts + pd.Timedelta(days=45)


def months(a, b):
    return (a - b).days / 30.44


def score(rows):
    """Share of ALL matched sites whose date falls in the FCC window (undated = miss)."""
    return np.mean([r is not None and r["lo"] <= r["date"] <= r["hi"] for r in rows]) if rows else np.nan


# ---------------- load ----------------
sen = pd.read_csv(SENTINEL_CSV)
sen["period_start"] = pd.to_datetime(sen["period_start"])
for s in DIRECTION:
    sen[f"c_{s}"] = sen[f"in_{s}"] - sen[f"ring_{s}"]
cands = {}
for pid, d in sen.sort_values("period_start").groupby("poly_id"):
    cands[pid] = {s: candidate_steps(d.set_index("period_start")[f"c_{s}"], DIRECTION[s]) for s in DIRECTION}

b = pd.read_csv(BUILD_CSV)
f = pd.read_csv(FCC_CSV)
f = f[f["lat"].notna() & f["lon"].notna()].reset_index(drop=True)
for c in ["first_filed", "first_sta", "first_granted"]:
    f[c] = pd.to_datetime(f[c], errors="coerce")
dist = haversine_m(b["gw_lat"].values[:, None], b["gw_lon"].values[:, None],
                   f["lat"].values[None, :], f["lon"].values[None, :])
j = dist.argmin(axis=1)
b["fcc_dist_m"] = dist[np.arange(len(b)), j]
b["filed"] = f["first_filed"].values[j]
b["anchor"] = f["first_sta"].fillna(f["first_granted"]).values[j]
b["anchor_kind"] = np.where(f["first_sta"].notna().values[j], "sta", "grant")
m = b[(b["fcc_dist_m"] <= MATCH_M) & b["filed"].notna() & b["anchor"].notna()
      & b["poly_id"].isin(cands)].copy().reset_index(drop=True)
m["lo"] = m["filed"] - pd.DateOffset(months=LEAD_MONTHS)
m["hi"] = m["anchor"] + pd.DateOffset(months=LAG_MONTHS)
print(f"Polygons with FCC filed + anchor dates within {MATCH_M} m: {len(m)} of {len(b)}  "
      f"(anchor = STA for {(m['anchor_kind'] == 'sta').sum()}, grant for {(m['anchor_kind'] == 'grant').sum()})")
if len(m) < 10:
    raise SystemExit("Too few FCC-matched polygons to calibrate.")


def evaluate(p, idx, windowed=False):
    rows = []
    for i in idx:
        r = m.loc[i]
        # candidates are quarter starts; shift the window so the scored quarter middle lands inside it
        q = pd.Timedelta(days=45)
        lo, hi = (r["lo"] - q, r["hi"] - q) if windowed else (None, None)
        date = mid(site_date(cands[r["poly_id"]], p, lo, hi))
        rows.append(None if date is None else {"date": date, "lo": r["lo"], "hi": r["hi"],
                                               "err": months(date, r["anchor"])})
    return rows


def summarize(name, rows):
    errs = np.array([r["err"] for r in rows if r is not None])
    return {
        "method": name, "sites": len(rows), "dated": int(len(errs)),
        "coverage": len(errs) / len(rows),
        "in_fcc_window_all": score(rows),
        "in_fcc_window_dated": np.mean([r["lo"] <= r["date"] <= r["hi"] for r in rows if r]) if len(errs) else np.nan,
        "within_1q_of_anchor": np.mean(np.abs(errs) <= NEAR_MONTHS) if len(errs) else np.nan,
        "median_err_mo": np.median(errs) if len(errs) else np.nan,
        "median_abs_err_mo": np.median(np.abs(errs)) if len(errs) else np.nan,
        "err_p10_mo": np.percentile(errs, 10) if len(errs) else np.nan,
        "err_p90_mo": np.percentile(errs, 90) if len(errs) else np.nan,
    }


all_idx = list(m.index)

# ---------------- 1. measure the current settings ----------------
cur = evaluate(CURRENT, all_idx)
summary = [summarize("current (date_gateways.py)", cur)]

# ---------------- 2. tune by cross-validation ----------------
combos = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
rng = np.random.default_rng(SEED)
fold = rng.permutation(len(all_idx)) % FOLDS
cv_rows = [None] * len(all_idx)
chosen = []
for k in range(FOLDS):
    train = [all_idx[i] for i in range(len(all_idx)) if fold[i] != k]
    test = [all_idx[i] for i in range(len(all_idx)) if fold[i] == k]
    best = max(combos, key=lambda p: score(evaluate(p, train)))
    chosen.append(best)
    for i, r in zip(test, evaluate(best, test)):
        cv_rows[all_idx.index(i)] = r
summary.append(summarize("tuned (5-fold CV, out-of-sample)", cv_rows))
final = max(combos, key=lambda p: score(evaluate(p, all_idx)))
print("\nThresholds picked in each CV fold:")
for k, p in enumerate(chosen):
    print(f"  fold {k}: {p}")
print(f"Best on all sites (use this in date_gateways.py): {final}")

# ---------------- 2b. earliest significant step instead of the largest (no FCC needed) ----------------
EARLIEST = {**CURRENT, "earliest": True}
ear = evaluate(EARLIEST, all_idx)
summary.append(summarize("current thresholds, earliest step", ear))
ear_cv = [None] * len(all_idx)
for k in range(FOLDS):
    train = [all_idx[i] for i in range(len(all_idx)) if fold[i] != k]
    test = [all_idx[i] for i in range(len(all_idx)) if fold[i] == k]
    best = max(([{**p, "earliest": True} for p in combos]), key=lambda p: score(evaluate(p, train)))
    for i, r in zip(test, evaluate(best, test)):
        ear_cv[all_idx.index(i)] = r
summary.append(summarize("earliest step, tuned (5-fold CV)", ear_cv))

# ---------------- 2c. earliest step, but no earlier than the first SpaceX gateway filings ----------------
# Applies anywhere (no FCC data needed): no Starlink gateway was built before spring 2019.
FLOOR = pd.Timestamp("2019-04-01")
FAR = pd.Timestamp("2100-01-01")


def evaluate_floor(p, idx):
    rows = []
    for i in idx:
        r = m.loc[i]
        date = mid(site_date(cands[r["poly_id"]], p, FLOOR, FAR))
        rows.append(None if date is None else {"date": date, "lo": r["lo"], "hi": r["hi"],
                                               "err": months(date, r["anchor"])})
    return rows


flo = evaluate_floor(EARLIEST, all_idx)
summary.append(summarize("earliest step, not before 2019-04", flo))
flo_largest = evaluate_floor(CURRENT, all_idx)
summary.append(summarize("largest step, not before 2019-04", flo_largest))

# ---------------- 3. FCC-windowed search ----------------
win = evaluate(CURRENT, all_idx, windowed=True)
summary.append(summarize("current, search limited to FCC window", win))

S = pd.DataFrame(summary)
S.round(3).to_csv("results/fcc_calibration_summary.csv", index=False)
pd.set_option("display.width", 200)
print("\nRESULTS (errors = Sentinel date - FCC anchor, months; anchor = first STA, else grant)")
print(S.round(2).to_string(index=False))

# ---------------- per-polygon table ----------------
out = m[["poly_id", "name", "fcc_dist_m", "filed", "anchor", "anchor_kind", "lo", "hi"]].copy()
for label, rows in [("current", cur), ("tuned_cv", cv_rows), ("earliest", ear), ("earliest_floor", flo), ("windowed", win)]:
    out[f"{label}_date"] = [r["date"].date() if r else None for r in rows]
    out[f"{label}_err_mo"] = [round(r["err"], 1) if r else None for r in rows]
    out[f"{label}_in_window"] = [(r["lo"] <= r["date"] <= r["hi"]) if r else None for r in rows]
out.to_csv("results/fcc_calibration.csv", index=False)

# ---------------- figure ----------------
fig, ax = plt.subplots(figsize=(8, 4))
bins = np.arange(-60, 61, 3)
for label, rows, color in [("current", cur, "tab:grey"), ("FCC-windowed", win, "tab:blue")]:
    e = np.clip([r["err"] for r in rows if r], -60, 60)
    ax.hist(e, bins=bins, alpha=0.55, label=f"{label} (n={len(e)})", color=color)
ax.axvspan(-NEAR_MONTHS, NEAR_MONTHS, color="green", alpha=0.1, label="±1 quarter")
ax.set_xlabel("Sentinel date − FCC 'ready to operate' date (months, clipped at ±60)")
ax.set_ylabel("polygons")
ax.set_title("How far Sentinel construction dates land from FCC paperwork")
ax.legend(fontsize=8)
fig.tight_layout()
fig.savefig("figures/fcc_error_hist.png", dpi=150)
print("\nWrote fcc_calibration.csv, fcc_calibration_summary.csv, fcc_error_hist.png")
