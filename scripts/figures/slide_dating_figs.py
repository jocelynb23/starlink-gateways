"""
slide_dating_figs.py — matplotlib versions of the dating charts in the final deck
(AECC5544_Final_Presentation_dating.pptx), styled to match it (Arial, VT maroon + grey).

Each figure is drawn at the exact size it occupies on the slide, so point sizes here
equal point sizes in PowerPoint.

  fig_build_years.png      slide 16  "Gateways by estimated build year"
  fig_fcc_vs_sentinel.png  slide 17  Sentinel step date vs FCC date, per site
  fig_fcc_method_compare.png slide 17  Sentinel alone vs searching within the FCC dates

Inputs: build_dates.csv, fcc_dating_check.csv, fcc_calibration_summary.csv
"""

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

MAROON, GREY = "#861f41", "#8c8c8c"
INK, INK2, MUTED, GRID = "#000000", "#404040", "#7f7f7f", "#e3e3e3"
NEAR_MONTHS = 4.5                    # "within 1 quarter", as in 05_fcc_compare.py
NO_GATEWAYS_BEFORE = pd.Timestamp("2019-04-01")

plt.rcParams.update({
    "font.family": "Arial", "font.size": 11, "axes.edgecolor": "#bfbfbf",
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False,
})


def style(ax):
    ax.tick_params(length=0, pad=4)
    ax.set_axisbelow(True)


# ---------------- slide 16: build years, split by NAIP visibility ----------------
# From build_dates.csv (date_gateways.py). Best date = clearing quarter, else radar quarter.
# Dates before 2019-04 are dropped: no Starlink gateway existed yet, so they are detector errors.
b = pd.read_csv("results/build_dates.csv")
b["q"] = b["clearing_quarter"].fillna(b["equipment_quarter"])
d = b[b["q"].notna()].copy()
d["start"] = pd.PeriodIndex(d["q"], freq="Q").start_time
n_dated, n_all = len(d), len(b)
dropped = d[d["start"] < NO_GATEWAYS_BEFORE]
d = d[d["start"] >= NO_GATEWAYS_BEFORE]
d["year"] = d["start"].dt.year
# Only sites NAIP actually photographs (GEE has a NAIP image there): outside that (Australia, NZ,
# Canada, Malaysia, Alaska, Hawaii) "not visible in NAIP" says nothing about when it was built.
covered = d["gee_naip_latest"].notna()
outside = d[~covered]
d = d[covered]
ct = pd.crosstab(d["year"], d["in_naip"].fillna(0).astype(int)).reindex(columns=[1, 0], fill_value=0)
ct = ct.reindex(range(ct.index.min(), ct.index.max() + 1), fill_value=0)
print(f"slide 16: {n_dated}/{n_all} dated, {len(dropped)} dropped before 2019-04 "
      f"({', '.join(dropped['name'])}), {len(d) + len(outside)} kept, {len(outside)} outside NAIP, "
      f"{len(d)} shown")
print(ct.to_string())
early, late = ct.loc[:2021], ct.loc[2023:]
print(f"slide 16 NAIP check: dated 2019-21 visible {early[1].sum()}/{early.sum().sum()}, "
      f"dated 2023+ visible {late[1].sum()}/{late.sum().sum()}")

fig, ax = plt.subplots(figsize=(382 / 72, 300 / 72))
x = [str(y) for y in ct.index]
b1 = ax.bar(x, ct[1], width=0.66, color=MAROON, zorder=2, label="Visible in 2021–23 NAIP photos")
b2 = ax.bar(x, ct[0], width=0.66, bottom=ct[1], color="#c8c8c8", zorder=2, edgecolor="white", lw=1.5,
            label="Not yet visible")
tot = ct.sum(axis=1)
for xi, t in zip(x, tot):
    ax.text(xi, t + 0.4, str(t), ha="center", va="bottom", fontsize=11, color=INK, fontweight="bold")
for rect, v in zip(b1, ct[1]):
    if v >= 3:
        ax.text(rect.get_x() + rect.get_width() / 2, v / 2, str(v), ha="center", va="center",
                fontsize=10, color="white")
ax.set_title(f"US gateways by estimated build year ({len(d)} sites)", fontsize=12, fontweight="bold",
             color=INK, pad=10)
ax.set_ylim(0, tot.max() * 1.12)
ax.set_yticks([])
ax.spines["left"].set_visible(False)
style(ax)
ax.legend(loc="upper right", fontsize=10, frameon=False, handlelength=1, borderaxespad=0.2)
fig.text(0.01, 0.01, f"Not shown: {len(outside)} sites NAIP doesn't cover (Australia, Alaska, Hawaii, others).",
         ha="left", va="bottom", fontsize=9, color=MUTED)
fig.tight_layout(pad=0.4, rect=(0, 0.06, 1, 1))
fig.savefig("figures/slides/fig_build_years.png", dpi=300, transparent=True)
plt.close(fig)


# ---------------- slide 17: Sentinel vs FCC scatter ----------------
def quarter_mid(q):
    if pd.isna(q):
        return pd.NaT
    y, k = int(q[:4]), int(q[-1])
    return pd.Timestamp(year=y, month=3 * (k - 1) + 1, day=1) + pd.Timedelta(days=45)


m = pd.read_csv("results/fcc_dating_check.csv")
for c in ["fcc_first_sta", "fcc_first_granted"]:
    m[c] = pd.to_datetime(m[c], errors="coerce")
m["anchor"] = m["fcc_first_sta"].fillna(m["fcc_first_granted"])
m["radar"] = m["equipment_quarter"].map(quarter_mid)
m["clear"] = m["clearing_quarter"].map(quarter_mid)
p = m[m["anchor"].notna()]


def hit(col):
    x = ((p[col] - p["anchor"]).dt.days / 30.44).dropna()
    return (x.abs() <= NEAR_MONTHS).mean(), len(x)


(r_hit, r_n), (c_hit, c_n) = hit("radar"), hit("clear")

lo, hi = pd.Timestamp("2018-01-01"), pd.Timestamp("2026-07-01")
fig, ax = plt.subplots(figsize=(395 / 72, 400 / 72))
q = pd.Timedelta(days=137)
ax.fill_between([lo, hi], [lo - q, hi - q], [lo + q, hi + q], color="#dcdcdc", alpha=0.6, lw=0, zorder=1)
ax.plot([lo, hi], [lo, hi], color=MUTED, lw=1.6, zorder=2)

both = p.dropna(subset=["radar", "clear"])
both = both[both["radar"] != both["clear"]]
ax.vlines(both["anchor"], both[["radar", "clear"]].min(axis=1), both[["radar", "clear"]].max(axis=1),
          color="#c4c4c4", lw=1.4, zorder=2)
ax.scatter(p["anchor"], p["clear"], s=46, color=GREY, edgecolor="white", lw=1, zorder=3)
ax.scatter(p["anchor"], p["radar"], s=50, marker="D", color=MAROON, edgecolor="white", lw=1, zorder=4)


ax.set_xlim(lo, hi); ax.set_ylim(lo, hi)
for a in (ax.xaxis, ax.yaxis):
    a.set_major_locator(mdates.YearLocator(2))
    a.set_minor_locator(mdates.YearLocator())
    a.set_major_formatter(mdates.DateFormatter("%Y"))
ax.grid(which="both", color=GRID, lw=0.7)
style(ax)
ax.set_xlabel("FCC date (first early-operation permit, else license)", labelpad=6)
ax.set_ylabel("Build date from Sentinel", labelpad=6)
ax.set_title("Sentinel date vs. FCC date (77 US sites)", fontsize=12, fontweight="bold", color=INK, pad=10)

handles = [
    Line2D([], [], marker="D", ls="none", ms=7, color=MAROON, mec="white",
           label=f"Radar step: {r_hit:.0%} within 1 quarter (n={r_n})"),
    Line2D([], [], marker="o", ls="none", ms=7, color=GREY, mec="white",
           label=f"Clearing step: {c_hit:.0%} within 1 quarter (n={c_n})"),
    Patch(facecolor="#dcdcdc", edgecolor="none", label="Band: within 1 quarter of the FCC date"),
]
ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.45, -0.13), ncol=1, frameon=False,
          fontsize=10, handletextpad=0.3, borderaxespad=0, labelcolor=INK)
fig.tight_layout(pad=0.4)
fig.savefig("figures/slides/fig_fcc_vs_sentinel.png", dpi=300, transparent=True)
plt.close(fig)

print(f"radar {r_hit:.0%} (n={r_n}), clearing {c_hit:.0%} (n={c_n})")
print("Wrote fig_build_years.png, fig_fcc_vs_sentinel.png")


# ---------------- slide 18: the FCC window, and Sentinel vs a random guess inside it ----------------
LIGHT, ORANGE = "#bdbdbd", "#c64600"
cal = pd.read_csv("results/fcc_calibration.csv",
                  parse_dates=["filed", "anchor", "lo", "hi", "windowed_date", "current_date"])

# (a) timeline diagram for one example site
ex = cal[(cal["name"] == "Chapel Hill, NC") & (cal["current_err_mo"].abs() > 24)].iloc[0]
fig, ax = plt.subplots(figsize=(390 / 72, 150 / 72))
ax.axvspan(ex.lo, ex.hi, ymin=0.3, ymax=0.7, color="#f6dccd", lw=0)
ax.axhline(0.5, color="#9a9a9a", lw=1.2, zorder=1)
for x, lab in [(ex.filed, "SpaceX applies"), (ex.anchor, "First STA")]:
    ax.plot([x, x], [0.3, 0.7], color=INK, lw=1.8, zorder=2)
ax.text(ex.filed, 0.76, "SpaceX\napplies", ha="right", va="bottom", fontsize=10, color=INK)
ax.text(ex.anchor, 0.76, "First\nSTA", ha="left", va="bottom", fontsize=10, color=INK)
ax.scatter([ex.windowed_date], [0.5], s=90, color=ORANGE, edgecolor="white", lw=1.5, zorder=4)
ax.scatter([ex.current_date], [0.5], s=90, color=LIGHT, edgecolor="white", lw=1.5, zorder=4)
ax.text(ex.current_date, 0.62, "Searching every year\npicks a later change", ha="center", va="bottom",
        fontsize=10, color=INK)
ax.set_xlim(ex.lo - pd.Timedelta(days=150), ex.current_date + pd.Timedelta(days=300))
ax.set_ylim(0, 1.25)
ax.xaxis.set_major_locator(mdates.YearLocator())
ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
ax.tick_params(axis="x", length=0, pad=0, labelsize=10)
ax.set_yticks([])
for sp in ("left", "bottom"):
    ax.spines[sp].set_visible(False)
fig.text(0.01, 0.97, "Example: Chapel Hill, NC", ha="left", va="top", fontsize=12, fontweight="bold",
         color=INK)
fig.text(0.01, 0.02, "Shaded: the FCC window, 12 months before applying to 6 months after the STA.\n"
         "Orange: Sentinel's pick inside the window (Feb 2021).", ha="left", va="bottom", fontsize=10,
         color=INK, linespacing=1.35)
fig.subplots_adjust(left=0.01, right=0.99, top=0.84, bottom=0.36)
fig.savefig("figures/slides/fig_fcc_window.png", dpi=300, transparent=True)
plt.close(fig)

# (b) is Sentinel doing better than a random quarter inside the same window?
d = cal[cal["windowed_date"].notna()]
hits, errs, wts = [], [], []
for _, r in d.iterrows():
    qs = pd.date_range(r.lo - pd.Timedelta(days=100), r.hi + pd.Timedelta(days=100), freq="QS") \
        + pd.Timedelta(days=45)
    qs = qs[(qs >= r.lo) & (qs <= r.hi)]
    e = np.abs((qs - r.anchor).days / 30.44)
    hits.append(np.mean(e <= NEAR_MONTHS)); errs += list(e); wts += [1 / len(e)] * len(e)
errs, wts = np.array(errs), np.array(wts)
o = np.argsort(errs)
rand_med = errs[o][np.searchsorted(np.cumsum(wts[o]) / wts.sum(), 0.5)]
rand_hit = np.mean(hits)
sen_hit = (d["windowed_err_mo"].abs() <= NEAR_MONTHS).mean()
sen_med = d["windowed_err_mo"].abs().median()
rng = np.random.default_rng(0)
sims = (rng.random((20000, len(hits))) < np.array(hits)).mean(axis=1)
p_val = (sims >= sen_hit).mean()
print(f"slide 18: {len(d)} sites; random-in-window {rand_hit:.0%} / {rand_med:.1f} mo, "
      f"Sentinel-in-window {sen_hit:.0%} / {sen_med:.1f} mo, p = {p_val:.4f}")

rows = [("Within 1 quarter of the STA date", 100 * rand_hit, 100 * sen_hit, "{:.0f}%"),
        ("Median error", rand_med, sen_med, "{:.1f} months")]
fig, axes = plt.subplots(len(rows), 1, figsize=(390 / 72, 190 / 72))
for ax, (label, a, w, fmt) in zip(axes, rows):
    top = max(a, w) * 1.45
    ax.barh([1, 0], [a, w], height=0.72, color=[LIGHT, ORANGE])
    for y, v in [(1, a), (0, w)]:
        ax.text(v + top * 0.02, y, fmt.format(v), va="center", fontsize=12, color=INK,
                fontweight="bold" if y == 0 else "normal")
    ax.set_xlim(0, top); ax.set_ylim(-0.6, 1.6)
    ax.set_axis_off()
    ax.set_title(label, loc="left", fontsize=12, fontweight="bold", color=INK, pad=3)
fig.legend(handles=[Patch(color=LIGHT, label="Random quarter in the window"),
                    Patch(color=ORANGE, label="Sentinel's pick in the window")],
           loc="lower left", bbox_to_anchor=(0, 0), ncol=2, fontsize=11, frameon=False,
           handlelength=1, columnspacing=1, borderaxespad=0)
fig.tight_layout(pad=0.3, h_pad=0.6, rect=(0, 0.13, 1, 1))
fig.savefig("figures/slides/fig_fcc_method_compare.png", dpi=300, transparent=True)
plt.close(fig)
print("Wrote fig_fcc_window.png, fig_fcc_method_compare.png")
