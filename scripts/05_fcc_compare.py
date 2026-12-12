"""
05_fcc_compare.py — Check the Sentinel construction dates against FCC filing dates.

Inputs (same folder):
  build_dates.csv          from date_gateways.py (Sentinel / embedding dates per polygon)
  data/fcc/locations.csv    from fcc_starlink_gateways.py (one row per FCC ground station,
                           with first_filed / first_sta / first_granted)

Each polygon is matched to the nearest FCC station within MATCH_M of its gateway point.
FCC dates are paperwork, not construction dates, but they bracket construction:
  first_filed    license application; pads are rarely built long before this
  first_sta      first Special Temporary Authority request; SpaceX usually files one when the
                 pad is ready, or nearly ready, to transmit -> best "operational by" date
  first_granted  license grant
So a Sentinel step well before first_filed is suspect, and the radar (equipment) step
should land near first_sta.

Outputs:
  fcc_dating_check.csv   one row per matched polygon, dates, gaps (months) and a verdict
  fcc_vs_sentinel.png    Sentinel dates vs FCC dates
"""

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

BUILD_CSV = "results/build_dates.csv"
FCC_CSV = "data/fcc/locations.csv"
MATCH_M = 1000          # FCC coordinates were within ~213 m of found gateways; allow slack
EARLY_MONTHS = 12       # Sentinel step this far before first_filed = "before filing (suspect)"
NEAR_MONTHS = 4.5       # |radar step - first STA| within this = match (±1 quarter + mid slack)
SIGNALS = ["NDVI", "VIS_BRIGHT", "VV"]


def haversine_m(lat1, lon1, lat2, lon2):
    r = np.pi / 180
    h = (np.sin((lat2 - lat1) * r / 2) ** 2
         + np.cos(lat1 * r) * np.cos(lat2 * r) * np.sin((lon2 - lon1) * r / 2) ** 2)
    return 2 * 6371000 * np.arcsin(np.sqrt(h))


def quarter_mid(q):
    """'2020Q2' -> middle of that quarter (composites are dated by their start)."""
    if not isinstance(q, str) or "Q" not in q:
        return pd.NaT
    y, n = q.split("Q")
    return pd.Timestamp(int(y), 3 * (int(n) - 1) + 1, 1) + pd.Timedelta(days=45)


def months(a, b):
    return (a - b).dt.days / 30.44


b = pd.read_csv(BUILD_CSV)
f = pd.read_csv(FCC_CSV)
f = f[f["lat"].notna() & f["lon"].notna()].reset_index(drop=True)
for c in ["first_filed", "first_sta", "first_granted"]:
    f[c] = pd.to_datetime(f[c], errors="coerce")

# ---------------- match polygons to FCC stations ----------------
d = haversine_m(b["gw_lat"].values[:, None], b["gw_lon"].values[:, None],
                f["lat"].values[None, :], f["lon"].values[None, :])
j = d.argmin(axis=1)
b["fcc_dist_m"] = d[np.arange(len(b)), j].round()
for c in ["call_sign", "site_id", "location", "kind", "status", "first_filed", "first_sta", "first_granted"]:
    b["fcc_" + c] = f[c].values[j]
m = b[b["fcc_dist_m"] <= MATCH_M].copy()
print(f"Polygons: {len(b)}   matched to an FCC station within {MATCH_M} m: {len(m)}")
print(f"  with first_filed {m['fcc_first_filed'].notna().sum()}, first_sta {m['fcc_first_sta'].notna().sum()}, "
      f"first_granted {m['fcc_first_granted'].notna().sum()}")

# ---------------- gaps ----------------
m["clear_mid"] = m["clearing_quarter"].map(quarter_mid)
m["equip_mid"] = m["equipment_quarter"].map(quarter_mid)
m["best_mid"] = m["clear_mid"].fillna(m["equip_mid"])
m["clear_minus_filed_mo"] = months(m["clear_mid"], m["fcc_first_filed"]).round(1)
m["best_minus_filed_mo"] = months(m["best_mid"], m["fcc_first_filed"]).round(1)
m["equip_minus_sta_mo"] = months(m["equip_mid"], m["fcc_first_sta"]).round(1)
m["equip_minus_granted_mo"] = months(m["equip_mid"], m["fcc_first_granted"]).round(1)
# "operational by" anchor: STA when there is one, else the grant
m["fcc_anchor"] = m["fcc_first_sta"].fillna(m["fcc_first_granted"])
for s in SIGNALS:
    m[f"{s}_minus_anchor_mo"] = months(m[f"{s}_quarter"].map(quarter_mid), m["fcc_anchor"]).round(1)


def verdict(r):
    if pd.isna(r["best_mid"]):
        return "no Sentinel date"
    if pd.isna(r["fcc_first_filed"]):
        return "no FCC filing date"
    if r["best_minus_filed_mo"] < -EARLY_MONTHS:
        return "Sentinel step before filing (suspect)"
    if pd.notna(r["equip_minus_sta_mo"]) and abs(r["equip_minus_sta_mo"]) <= NEAR_MONTHS:
        return "radar step matches first STA"
    return "plausible (after filing)"


m["verdict"] = m.apply(verdict, axis=1)

keep = ["poly_id", "name", "fcc_call_sign", "fcc_site_id", "fcc_location", "fcc_dist_m", "fcc_status",
        "clearing_quarter", "equipment_quarter", "fcc_first_filed", "fcc_first_sta", "fcc_first_granted",
        "clear_minus_filed_mo", "best_minus_filed_mo", "equip_minus_sta_mo", "equip_minus_granted_mo",
        *[f"{s}_minus_anchor_mo" for s in SIGNALS], "est_build_year", "flags", "verdict"]
m[keep].sort_values(["verdict", "name"]).to_csv("results/fcc_dating_check.csv", index=False)

# ---------------- summary ----------------
print("\nVERDICTS")
print(m["verdict"].value_counts().to_string())


def describe(col, label):
    x = m[col].dropna()
    if len(x):
        print(f"  {label}: median {x.median():+.1f} mo, IQR {x.quantile(.25):+.1f} to {x.quantile(.75):+.1f} (n={len(x)})")


print("\nGAPS (Sentinel minus FCC, months; positive = Sentinel later)")
describe("clear_minus_filed_mo", "clearing - first filed ")
describe("equip_minus_sta_mo", "radar    - first STA   ")
describe("equip_minus_granted_mo", "radar    - first grant ")
print("\nWHICH SENTINEL SIGNAL TRACKS THE FCC 'OPERATIONAL BY' DATE BEST (|gap| to STA, else grant)")
for s in SIGNALS:
    x = m[f"{s}_minus_anchor_mo"].dropna()
    if len(x):
        print(f"  {s:10s} median |gap| {x.abs().median():5.1f} mo, within +/-{NEAR_MONTHS} mo: "
              f"{(x.abs() <= NEAR_MONTHS).mean():.0%} (n={len(x)})")
early = m[m["verdict"].str.startswith("Sentinel step before")]
if len(early):
    print("\nSUSPECT EARLY SENTINEL DATES")
    print(early[["name", "clearing_quarter", "equipment_quarter", "fcc_first_filed", "fcc_first_sta"]]
          .to_string(index=False))

# ---------------- figure ----------------
p = m[m["fcc_anchor"].notna()]
if len(p):
    fig, ax = plt.subplots(figsize=(6.5, 6))
    ax.scatter(p["fcc_anchor"], p["equip_mid"], s=22, label="radar (equipment) step", color="tab:red")
    ax.scatter(p["fcc_anchor"], p["clear_mid"], s=22, marker="x", label="clearing step", color="tab:green")
    lo = pd.Timestamp("2017-01-01"); hi = pd.Timestamp("2027-01-01")
    ax.plot([lo, hi], [lo, hi], color="grey", lw=1)
    q = pd.Timedelta(days=137)
    ax.fill_between([lo, hi], [lo - q, hi - q], [lo + q, hi + q], color="grey", alpha=0.15,
                    label="±1 quarter")
    ax.set_xlim(lo, hi); ax.set_ylim(lo, hi)
    ax.set_xlabel("FCC first STA (or grant, if no STA)")
    ax.set_ylabel("Sentinel step date (quarter middle)")
    ax.set_title("Sentinel construction dates vs FCC paperwork")
    ax.legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig("figures/fcc_vs_sentinel.png", dpi=150)

print("\nWrote fcc_dating_check.csv" + (", fcc_vs_sentinel.png" if len(p) else ""))
