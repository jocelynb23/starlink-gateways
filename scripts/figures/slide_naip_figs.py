"""
slide_naip_figs.py — two ways to compare each US gateway's Sentinel build date with the
exact day its own NAIP photo was taken. Styled like slide_dating_figs.py (Arial, VT maroon + grey).

  fig_naip_timeline.png   one row per site: build quarter (dot) vs NAIP photo day (tick)
  fig_naip_gap_hist.png   months between the build date and the NAIP photo, by visibility

Rules (same as slide 16): sites NAIP covers, with a Sentinel date, dated 2019-04 or later.
Build date = clearing quarter, else radar quarter.
  Visible in NAIP  -> agrees if the build quarter ENDS before the photo
  Not visible      -> agrees if the build quarter ENDS on/after the photo
Gaps use the quarter midpoint.

Inputs: build_dates.csv
"""

import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

MAROON, GREY, LIGHT = "#861f41", "#8c8c8c", "#c8c8c8"
INK, INK2, MUTED, GRID = "#000000", "#404040", "#7f7f7f", "#e3e3e3"
NO_GATEWAYS_BEFORE = pd.Timestamp("2019-04-01")

plt.rcParams.update({
    "font.family": "Arial", "font.size": 11, "axes.edgecolor": "#bfbfbf",
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False,
})


def style(ax):
    ax.tick_params(length=0, pad=4)
    ax.set_axisbelow(True)


# ---------------- data ----------------
b = pd.read_csv("results/build_dates.csv")
b["q"] = b["clearing_quarter"].fillna(b["equipment_quarter"])
d = b[b["q"].notna() & b["gee_naip_latest"].notna()].copy()
per = pd.PeriodIndex(d["q"], freq="Q")
d["q_start"], d["q_end"] = per.start_time, per.end_time.normalize()
d["build"] = d["q_start"] + pd.Timedelta(days=45)
d["photo"] = pd.to_datetime(d["gee_naip_latest"])
d = d[d["q_start"] >= NO_GATEWAYS_BEFORE]
d["visible"] = d["in_naip"].fillna(0).astype(int) == 1
d["gap_mo"] = (d["build"] - d["photo"]).dt.days / 30.44
d["agrees"] = np.where(d["visible"], d["q_end"] < d["photo"], d["q_end"] >= d["photo"])

vis, nvis = d[d["visible"]], d[~d["visible"]]
v_ok, n_ok = int(vis["agrees"].sum()), int(nvis["agrees"].sum())
print(f"{len(d)} sites: visible {v_ok}/{len(vis)} built before photo, "
      f"not visible {n_ok}/{len(nvis)} built after photo")
print("Disagree:", ", ".join(d.loc[~d["agrees"], "name"]))


def short(name):
    name = name.replace("Gateway", "").replace(" GW", "").strip().strip(",")
    return name.replace('The "Vandenberg AFB"', "Vandenberg")


# ---------------- figure 1: per-site timeline ----------------
groups = [(f"Visible in NAIP photo: {v_ok} of {len(vis)} built before it", vis, MAROON),
          (f"Not visible in NAIP photo: {n_ok} of {len(nvis)} built after it", nvis, GREY)]
fig, axes = plt.subplots(2, 1, figsize=(395 / 72, 430 / 72), sharex=True,
                         gridspec_kw={"height_ratios": [len(vis) + 3, len(nvis) + 3]})
lo, hi = pd.Timestamp("2019-01-01"), pd.Timestamp("2026-07-01")
for ax, (title, g, color) in zip(axes, groups):
    g = g.sort_values(["build", "photo"]).reset_index(drop=True)
    y = np.arange(len(g))[::-1]
    for yi, (_, r) in zip(y, g.iterrows()):
        ax.plot([r["build"], r["photo"]], [yi, yi], color=LIGHT, lw=1, zorder=1)
        ax.plot([r["photo"]] * 2, [yi - 0.42, yi + 0.42], color=INK, lw=1.3, zorder=2)
        if r["agrees"]:
            ax.scatter(r["build"], yi, s=22, color=color, edgecolor="white", lw=0.6, zorder=3)
        else:
            ax.scatter(r["build"], yi, s=26, facecolor="white", edgecolor=color, lw=1.4, zorder=3)
    bad = g.loc[~g["agrees"], "name"].map(short).tolist()
    if bad:
        ax.text(0.01, 0.03, "Disagree:\n" + "\n".join(bad), transform=ax.transAxes, ha="left",
                va="bottom", fontsize=9, color=INK2, linespacing=1.25)
    ax.set_ylim(-1.2, len(g) + 0.2)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.grid(axis="x", which="major", color=GRID, lw=0.7)
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold", color=INK, pad=4)
    style(ax)
axes[-1].set_xlim(lo, hi)
axes[-1].xaxis.set_major_locator(mdates.YearLocator())
axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
handles = [
    Line2D([], [], marker="o", ls="none", ms=6, color=MAROON, mec="white", label="Our build date (quarter)"),
    Line2D([], [], marker="|", ls="none", ms=10, mew=1.5, color=INK, label="Day of that site's NAIP photo"),
    Line2D([], [], marker="o", ls="none", ms=6, mfc="white", mec=INK2, mew=1.3, label="Disagrees with NAIP"),
]
fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False, fontsize=9,
           handletextpad=0.2, columnspacing=0.9, borderaxespad=0.2)
fig.tight_layout(pad=0.4, h_pad=0.8, rect=(0, 0.04, 1, 1))
fig.savefig("figures/slides/fig_naip_timeline.png", dpi=300, transparent=True)
plt.close(fig)


# ---------------- figure 2: histogram of months from photo to build ----------------
bins = np.arange(-54, 57, 6)
fig, ax = plt.subplots(figsize=(382 / 72, 300 / 72))
clip = lambda s: s.clip(bins[0] + 0.1, bins[-1] - 0.1)
ax.hist([clip(vis["gap_mo"]), clip(nvis["gap_mo"])], bins=bins, stacked=True, color=[MAROON, LIGHT],
        edgecolor="white", lw=1.2, zorder=2,
        label=[f"Visible in NAIP ({len(vis)})", f"Not visible ({len(nvis)})"])
top = ax.get_ylim()[1]
ax.set_ylim(0, top * 1.5)
ax.set_yticks(range(0, int(top) + 1, 2))
ax.vlines(0, 0, top * 1.08, color=INK, lw=1.5, zorder=3)
ax.text(0, top * 1.1, "NAIP photo day", ha="center", va="bottom", fontsize=10, color=INK)
ax.text(-3, top * 1.47, f"Built before photo:\n{v_ok} of {len(vis)} visible sites", ha="right", va="top",
        fontsize=10, color=MAROON, fontweight="bold")
ax.text(3, top * 1.47, f"Built after photo:\n{n_ok} of {len(nvis)} not-visible sites", ha="left", va="top",
        fontsize=10, color=GREY, fontweight="bold")
ticks = np.arange(-48, 49, 12)
ax.set_xticks(ticks)
ax.set_xticklabels([f"{t // 12:+d} yr" if t else "0" for t in ticks])
ax.set_xlim(bins[0], bins[-1])
ax.set_xlabel("Our build date minus the site's NAIP photo date", labelpad=6)
ax.set_ylabel("Sites", labelpad=6)
ax.grid(axis="y", color=GRID, lw=0.7)
style(ax)
ax.set_title(f"Build date vs. NAIP photo date ({len(d)} US sites)", fontsize=12, fontweight="bold",
             color=INK, pad=10)
ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2, fontsize=10, frameon=False,
          handlelength=1, borderaxespad=0)
fig.tight_layout(pad=0.4)
fig.savefig("figures/slides/fig_naip_gap_hist.png", dpi=300, transparent=True)
plt.close(fig)
print("Wrote fig_naip_timeline.png, fig_naip_gap_hist.png")
