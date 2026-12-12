"""
slide_fcc_stats.py — slide 17's simple agreement numbers: our Sentinel build date vs the FCC date.
Replaces the scatter (fig_fcc_vs_sentinel.png) with stat tiles. Styled like slide_dating_figs.py.

FCC date = SpaceX's first STA. (Every matched site with an FCC date has one, so no license-grant fallback.)
Our date = clearing quarter, else radar quarter, at the quarter midpoint; dates before 2019-04 dropped.

  fig_fcc_stats.png   drawn at 395 x 400 pt, the size it occupies on the slide

Input: fcc_dating_check.csv
"""

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

MAROON, TRACK = "#861f41", "#e6e6e6"
INK, INK2, MUTED = "#000000", "#404040", "#7f7f7f"
plt.rcParams.update({"font.family": "Arial"})


def quarter_mid(q):
    return pd.NaT if pd.isna(q) else pd.Period(q, freq="Q").start_time + pd.Timedelta(days=45)


m = pd.read_csv("results/fcc_dating_check.csv")
for c in ["fcc_first_sta", "fcc_first_granted"]:
    m[c] = pd.to_datetime(m[c], errors="coerce")
m["fcc"] = m["fcc_first_sta"].fillna(m["fcc_first_granted"])
m["ours"] = m["clearing_quarter"].fillna(m["equipment_quarter"]).map(quarter_mid)
n_matched = int(m["fcc"].notna().sum())   # 77: one matched site (Dumas, TX) is still pending
p = m.dropna(subset=["fcc", "ours"])
p = p[p["ours"] >= pd.Timestamp("2019-04-01")]
gap = (p["ours"] - p["fcc"]).dt.days / 30.44
n = len(gap)
w6, w12 = (gap.abs() <= 6).mean(), (gap.abs() <= 12).mean()
med_abs, med_signed = gap.abs().median(), gap.median()
r = np.corrcoef(p["fcc"].map(pd.Timestamp.toordinal), p["ours"].map(pd.Timestamp.toordinal))[0, 1]
print(f"{n} of {n_matched} matched sites: within 6 mo {w6:.0%}, within 1 yr {w12:.0%}, "
      f"median gap {med_abs:.1f} mo, median signed {med_signed:+.1f} mo, r = {r:.2f}")

fig = plt.figure(figsize=(395 / 72, 400 / 72))
fig.text(0.02, 0.97, f"Our date vs. the FCC date ({n} US sites)", ha="left", va="top", fontsize=12,
         fontweight="bold", color=INK)

rows = [(f"{w6:.0%}", "within 6 months", w6),
        (f"{w12:.0%}", "within 1 year", w12),
        (f"{med_abs:.1f}", "months: typical (median) gap", None)]
y0, dy = 0.78, 0.25
for i, (big, label, frac) in enumerate(rows):
    y = y0 - i * dy
    fig.text(0.02, y, big, ha="left", va="center", fontsize=40, fontweight="bold", color=MAROON)
    fig.text(0.33, y + 0.025, label, ha="left", va="center", fontsize=14, color=INK)
    if frac is not None:
        ax = fig.add_axes([0.33, y - 0.045, 0.63, 0.035])
        ax.barh(0, 1, color=TRACK, height=1)
        ax.barh(0, frac, color=MAROON, height=1)
        ax.set_xlim(0, 1); ax.set_ylim(-0.5, 0.5); ax.set_axis_off()
    else:
        fig.text(0.33, y - 0.04, f"Ours usually ~{med_signed:.0f} months after the STA",
                 ha="left", va="center", fontsize=11, color=INK2)

fig.text(0.02, 0.03, f"FCC date: SpaceX's first STA (early permission to operate).\n"
         f"{n} of the {n_matched} matched sites have a Sentinel date.",
         ha="left", va="bottom", fontsize=10, color=MUTED, linespacing=1.35)
fig.savefig("figures/slides/fig_fcc_stats.png", dpi=300, transparent=True)
print("Wrote fig_fcc_stats.png")
