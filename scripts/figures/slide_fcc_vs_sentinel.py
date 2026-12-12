"""
slide_fcc_vs_sentinel.py — slide-ready version of fcc_vs_sentinel.png.

Reads fcc_dating_check.csv (written by 05_fcc_compare.py) and draws the same comparison:
Sentinel step date (radar and clearing) vs the FCC "operational by" date (first STA, else grant).

Outputs: slide_fcc_vs_sentinel.png (300 dpi) and slide_fcc_vs_sentinel.svg
"""

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

CSV = "results/fcc_dating_check.csv"
NEAR_MONTHS = 4.5                   # same "±1 quarter" tolerance as 05_fcc_compare.py
NO_GATEWAYS_BEFORE = pd.Timestamp("2019-04-01")

RADAR = "#eb6834"                   # orange
CLEAR = "#2a78d6"                   # blue
INK, INK2, MUTED, GRID = "#1f1f1e", "#52514e", "#8a8984", "#e6e5e1"
SURFACE = "#ffffff"

plt.rcParams.update({
    "font.family": ["Segoe UI", "DejaVu Sans"],
    "font.size": 13, "axes.edgecolor": MUTED, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "svg.fonttype": "none",
})


def quarter_mid(q):
    if pd.isna(q):
        return pd.NaT
    y, k = int(q[:4]), int(q[-1])
    return pd.Timestamp(year=y, month=3 * (k - 1) + 1, day=1) + pd.Timedelta(days=45)


m = pd.read_csv(CSV)
for c in ["fcc_first_sta", "fcc_first_granted"]:
    m[c] = pd.to_datetime(m[c], errors="coerce")
m["anchor"] = m["fcc_first_sta"].fillna(m["fcc_first_granted"])
m["radar"] = m["equipment_quarter"].map(quarter_mid)
m["clear"] = m["clearing_quarter"].map(quarter_mid)
p = m[m["anchor"].notna()].copy()


def hit_rate(col):
    x = ((p[col] - p["anchor"]).dt.days / 30.44).dropna()
    return (x.abs() <= NEAR_MONTHS).mean(), len(x)


r_hit, r_n = hit_rate("radar")
c_hit, c_n = hit_rate("clear")

lo, hi = pd.Timestamp("2018-01-01"), pd.Timestamp("2026-07-01")
fig = plt.figure(figsize=(13.333, 7.5), facecolor=SURFACE)
ax = fig.add_axes([0.075, 0.135, 0.44, 0.72])
ax.set_facecolor(SURFACE)

# "no gateways existed yet" zone: any date down here is an artifact
ax.axhspan(lo, NO_GATEWAYS_BEFORE, color="#f3f2ef", zorder=0, lw=0)
ax.text(pd.Timestamp("2021-04-01"), lo + pd.Timedelta(days=260), "Before any Starlink gateway existed\n(dates here are artifacts)",
        ha="center", va="center", fontsize=10.5, color=MUTED, style="italic")

# ±1 quarter band + same-date line
q = pd.Timedelta(days=137)
ax.fill_between([lo, hi], [lo - q, hi - q], [lo + q, hi + q], color="#d9d8d3", alpha=0.55, lw=0, zorder=1)
ax.plot([lo, hi], [lo, hi], color=MUTED, lw=1.2, zorder=2)
lab = pd.Timestamp("2025-01-01")
ax.text(lab, lab - pd.Timedelta(days=170), "same date ±1 quarter", rotation=45, rotation_mode="anchor",
        ha="center", va="top", fontsize=10.5, color=INK2, transform_rotates_text=True)

# connect the two dates for the same site
both = p.dropna(subset=["radar", "clear"])
both = both[both["radar"] != both["clear"]]
ax.vlines(both["anchor"], both[["radar", "clear"]].min(axis=1), both[["radar", "clear"]].max(axis=1),
          color="#c9c8c2", lw=1, zorder=2)

ax.scatter(p["anchor"], p["clear"], s=70, color=CLEAR, edgecolor=SURFACE, lw=1.5, zorder=4,
           label=f"Clearing step (vegetation loss / bright gravel)  —  {c_hit:.0%} within ±1 qtr, n={c_n}")
ax.scatter(p["anchor"], p["radar"], s=70, marker="D", color=RADAR, edgecolor=SURFACE, lw=1.5, zorder=3,
           label=f"Radar step (metal: antennas, fencing)  —  {r_hit:.0%} within ±1 qtr, n={r_n}")

# reading guides
ax.annotate("Satellite sees change\nlater than the paperwork", xy=(0.02, 0.985), xycoords="axes fraction",
            fontsize=11, color=INK2, va="top")
ax.annotate("earlier than\nthe paperwork", xy=(0.97, 0.25), xycoords="axes fraction",
            fontsize=11, color=INK2, ha="right", va="bottom")

ax.set_xlim(lo, hi); ax.set_ylim(lo, hi)
ax.set_aspect("equal")
for a in (ax.xaxis, ax.yaxis):
    a.set_major_locator(mdates.YearLocator())
    a.set_major_formatter(mdates.DateFormatter("%Y"))
ax.grid(color=GRID, lw=0.8, zorder=0)
ax.set_axisbelow(True)
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
ax.tick_params(length=0, pad=6)
ax.set_xlabel("FCC paperwork date\n(first temporary operating authority, else license grant)", labelpad=8)
ax.set_ylabel("Construction date from Sentinel imagery", labelpad=8)

fig.text(0.04, 0.945, "Do satellite-detected build dates match FCC filings?", fontsize=22,
         fontweight="bold", color=INK, ha="left", va="center")
fig.text(0.04, 0.895, f"{p['poly_id'].nunique()} US gateway sites. Each vertical line joins the two dates for one site; "
         "points inside the grey band agree with the FCC.", fontsize=12.5, color=INK2, ha="left", va="center")

# right-hand key
X, Y = 0.585, 0.76
def key(y, marker, color, title, body, stat):
    fig.lines.append(plt.Line2D([X + 0.008], [y - 0.004], marker=marker, ms=11, color=color,
                                mec=SURFACE, mew=1.5, ls="none", transform=fig.transFigure))
    fig.text(X + 0.03, y, title, fontsize=15, fontweight="bold", color=INK, va="center")
    fig.text(X + 0.03, y - 0.04, body, fontsize=12, color=INK2, va="top", linespacing=1.45)
    fig.text(X + 0.03, y - 0.165, stat, fontsize=12, color=INK, va="top")

key(Y, "o", CLEAR, "Clearing step  (Sentinel-2, optical)",
    "Vegetation drops out and bright gravel appears\ninside the site vs. the land around it.\nMarks the start of ground work.",
    f"{c_hit:.0%} within ±1 quarter of FCC date  (n = {c_n})")
key(Y - 0.29, "D", RADAR, "Radar step  (Sentinel-1, radar)",
    "Radar echo jumps when metal goes up: dish\nantennas, fencing, equipment shelters.\nSees through clouds; marks hardware install.",
    f"{r_hit:.0%} within ±1 quarter of FCC date  (n = {r_n})")
fig.text(X, Y - 0.6, "Neither signal alone is reliable: median miss ≈ 7 months.\n"
         "Limiting the search to the FCC filing window\nraises agreement to 61% (median miss 3.6 months).",
         fontsize=12, color=INK2, va="top", linespacing=1.45)

fig.savefig("figures/slides/slide_fcc_vs_sentinel.png", dpi=225, facecolor=SURFACE)
fig.savefig("figures/slides/slide_fcc_vs_sentinel.svg", facecolor=SURFACE)
print(f"radar within ±1 qtr: {r_hit:.0%} (n={r_n});  clearing: {c_hit:.0%} (n={c_n})")
print("Wrote slide_fcc_vs_sentinel.png / .svg")
