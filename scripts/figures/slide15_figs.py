"""
slide15_figs.py — matplotlib figures for the Sentinel-1 slide (slide 15), plus the deck update.

Inputs (from 07_s1_site_figure.js, downloaded into this folder):
  s1_site_timeseries.csv   per-pass VV inside the polygon and in the 50–300 m ring

Outputs:
  fig_s1_inside_vs_ring.png   radar brightness, inside vs ring, over time
  fig_s1_site_map.png         to-scale diagram of inside vs ring
  and, if DECK_IN exists, DECK_OUT with slide 15 rebuilt around the two figures.

Usage:  python slide15_figs.py [timeseries.csv]
"""

import os
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

TS_CSV = sys.argv[1] if len(sys.argv) > 1 else "data/gee_exports/s1_site_timeseries.csv"
DECK_IN = Path.home() / "Downloads" / "AECC5544_Final_Presentation_dating_v3.pptx"   # updated in place
DECK_OUT = Path(os.environ.get("DECK_OUT", Path.home() / "Downloads" / "AECC5544_Final_Presentation_dating_v3.pptx"))

# The radar step (equipment installed) is found automatically: the pass where the mean
# inside-minus-ring contrast of the next STEP_N passes differs most from the previous STEP_N.
STEP_N = 20
ROLL = 9               # passes in the rolling median line

MAROON, GREY = "#861f41", "#8c8c8c"
INK, INK2, MUTED, GRID = "#000000", "#404040", "#7f7f7f", "#e3e3e3"
plt.rcParams.update({
    "font.family": "Arial", "font.size": 11, "axes.edgecolor": "#bfbfbf",
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False,
})

# Slide positions in points (slide is 720 x 540)
POS_MAP = (28, 132, 272, 300)
POS_CHART = (312, 128, 398, 215)
POS_TEXT = (322, 352, 390, 180)


# ---------------- radar time series ----------------
ts = pd.read_csv(TS_CSV).dropna(subset=["in_VV", "ring_VV"])
ts["date"] = pd.to_datetime(ts["date"])
# Different orbits see the site from different angles and sit a few dB apart: keep the most common one.
counts = ts.groupby(["pass", "orbit"]).size().sort_values(ascending=False)
print("passes per orbit:\n" + counts.to_string())
best = counts.index[0]
ts = ts[(ts["pass"] == best[0]) & (ts["orbit"] == best[1])].sort_values("date")
for c in ["in_VV", "ring_VV"]:
    ts[c + "_s"] = ts[c].rolling(ROLL, center=True, min_periods=2).median()

c = (ts["in_VV"] - ts["ring_VV"]).to_numpy()
gain = [c[i:i + STEP_N].mean() - c[i - STEP_N:i].mean() for i in range(STEP_N, len(c) - STEP_N)]
i_step = STEP_N + int(np.argmax(gain))
step_date = ts["date"].iloc[i_step]
before = c[:i_step].mean()
print(f"radar step at {step_date:%Y-%m-%d}: +{max(gain):.1f} dB; contrast before {before:.1f} dB, "
      f"after {c[i_step:].mean():.1f} dB")

fig, ax = plt.subplots(figsize=(POS_CHART[2] / 72, POS_CHART[3] / 72))
if before < -1.5:   # pad darker than its surroundings before the step: cleared, graded ground
    ax.axvspan(ts["date"].iloc[0], step_date, color="#f3e6ea", lw=0, zorder=0)
ax.axvline(step_date, color=INK2, lw=1.6, ls=(0, (4, 2)), zorder=1)
for col, color, z in [("ring_VV", GREY, 2), ("in_VV", MAROON, 3)]:
    ax.scatter(ts["date"], ts[col], s=12, color=color, alpha=0.28, lw=0, zorder=z)
    ax.plot(ts["date"], ts[col + "_s"], color=color, lw=3, zorder=z, solid_capstyle="round")
ax.set_ylabel("Radar brightness (dB)")
ax.xaxis.set_major_locator(mdates.YearLocator())
ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
ax.yaxis.grid(color=GRID, lw=0.7)
ax.tick_params(length=0, pad=4)
ax.set_axisbelow(True)
ax.set_title("Bellingham, WA: radar brightness, inside vs. ring", fontsize=12,
             fontweight="bold", color=INK, pad=8, loc="left")
handles = [Line2D([], [], color=MAROON, lw=3, label="Inside (gateway site)"),
           Line2D([], [], color=GREY, lw=3, label="Ring (50–300 m around it)"),
           Line2D([], [], color=INK2, lw=1.6, ls=(0, (4, 2)), label=f"Equipment installed (~{step_date:%b %Y})")]
if before < -1.5:
    handles.append(Patch(facecolor="#f3e6ea", label="Cleared ground, darker than surroundings"))
ax.legend(handles=handles,
          loc="upper left", bbox_to_anchor=(-0.02, -0.12), ncol=2, fontsize=9.5, frameon=False,
          handlelength=1.4, borderaxespad=0, columnspacing=1.2)
fig.tight_layout(pad=0.4)
fig.savefig("figures/slides/fig_s1_inside_vs_ring.png", dpi=300, transparent=True)
plt.close(fig)


# ---------------- inside vs outside diagram ----------------
# A to-scale sketch of what the code compares: the pad, a 50 m gap that is skipped (pixels there
# mix pad and surroundings), and the 50-300 m ring. Buffering a square by r = a rounded square
# of corner radius r, which is what FancyBboxPatch's "round,pad=r" draws.
from matplotlib.patches import FancyBboxPatch
PAD = 70                       # pad side in metres (typical polygon is ~500-700 m^2 per dish group)
fig = plt.figure(figsize=(POS_MAP[2] / 72, POS_MAP[3] / 72))
ax = fig.add_axes([0.0, 0.0, 1, 1])
half = PAD / 2
def buffered(r, **kw):
    return FancyBboxPatch((-half, -half), PAD, PAD, boxstyle=f"round,pad={r}", **kw)
ax.add_patch(buffered(300, facecolor="#e6e6e6", edgecolor="#9a9a9a", lw=1.5))
ax.add_patch(buffered(50, facecolor="white", edgecolor="#9a9a9a", lw=1.5, ls=(0, (4, 3))))
ax.add_patch(FancyBboxPatch((-half, -half), PAD, PAD, boxstyle="square,pad=0", facecolor=MAROON,
                            edgecolor="none"))
R = half + 300
ax.set_xlim(-R - 10, R + 10); ax.set_ylim(-R - 150, R + 10)
ax.set_aspect("equal"); ax.set_axis_off()
ax.text(0, half + 205, "Ring, 50–300 m:\nthe surroundings", ha="center", va="center", fontsize=11,
        color=INK, fontweight="bold")
ax.annotate("Inside:\nthe gateway pad", xy=(half, half), xytext=(half + 70, half + 95),
            fontsize=10.5, color=INK, ha="left", va="center",
            arrowprops=dict(arrowstyle="-", color=INK, lw=1.2, shrinkA=2, shrinkB=0))
ax.annotate("0–50 m gap:\nskipped", xy=(-half - 40, -half - 20), xytext=(-R + 30, -half - 140),
            fontsize=10.5, color=INK, ha="left", va="center",
            arrowprops=dict(arrowstyle="-", color=INK, lw=1.2, shrinkA=2, shrinkB=0))
ax.text(-R - 5, -R - 75, "Signal = inside − ring.\nSeasons and weather hit both,\nso they cancel out.",
        ha="left", va="center", fontsize=11, color=INK, linespacing=1.4)
fig.savefig("figures/slides/fig_s1_site_map.png", dpi=300, transparent=True)
plt.close(fig)
print("Wrote fig_s1_inside_vs_ring.png, fig_s1_site_map.png")


# ---------------- deck: rebuild slide 15 ----------------
if DECK_IN.exists():
    from pptx import Presentation
    from pptx.util import Pt
    prs = Presentation(str(DECK_IN))
    s = prs.slides[14]
    pics = [sh for sh in s.shapes if sh.shape_type == 13 and sh.top > Pt(100)]   # the two old images
    lines = [sh for sh in s.shapes if sh.shape_type in (1, 9) and sh.width < Pt(3) and sh.top > Pt(200)]  # arrow
    for sh in pics + lines:
        sh._element.getparent().remove(sh._element)
    text = [sh for sh in s.shapes if sh.has_text_frame and "Equipment installed" in sh.text_frame.text][0]
    text.left, text.top, text.width, text.height = (Pt(v) for v in POS_TEXT)
    # make the bullets describe this site's chart
    ps = text.text_frame.paragraphs
    if before < -1.5:
        for r, t in zip(ps[0].runs, [f"Darker than its surroundings before ~{step_date:%b %Y}", "",
                                     ": cleared, graded ground.",
                                     " Smooth, bare, graded ground reflects radar away from the "
                                     "satellite, like a mirror, so it looks dark."]):
            r.text = t
    ps[2].runs[0].text = (f"Equipment installed (~ {step_date:%b %Y}): radar jumps "
                          f"{max(gain):.0f} dB as metal goes up.")
    for path, pos, alt in [
        ("figures/slides/fig_s1_site_map.png", POS_MAP, "Aerial photo of the gateway with the polygon and the 50-300 m ring outlined"),
        ("figures/slides/fig_s1_inside_vs_ring.png", POS_CHART, "Radar brightness over time inside the gateway site vs the surrounding ring"),
    ]:
        pic = s.shapes.add_picture(path, *(Pt(v) for v in pos))
        pic._element.nvPicPr.cNvPr.set("descr", alt)
    prs.save(str(DECK_OUT))
    print(f"Removed {len(pics)} images and {len(lines)} arrow; wrote {DECK_OUT}")
