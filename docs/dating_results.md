# Dating gateway construction: embedding vs Sentinel

Results from `scripts/date_gateways.py` (run 2026-11-05) on 94 gateway polygons. Full per-polygon table: `results/build_dates.csv`; figures: `figures/build_timeline.png`, `figures/flagged_sites.png`.

## Methods in one line each

- **Embedding (`gee/02c_build_year.js`)**: year-over-year cosine similarity of the annual satellite embedding, inside the polygon minus a 50–300 m ring; the year with the biggest local drop is the build year.
- **Sentinel (`gee/03_sentinel.js` + `scripts/date_gateways.py`)**: quarterly Sentinel-2 / Sentinel-1 composites, inside minus ring. A "step" is the quarter where the 4-quarter mean after it differs most from the 4-quarter mean before it. A step only counts if it's large enough and at least 2× the pre-step noise. NDVI drop or brightness rise = **clearing**; VV radar rise = **equipment**.

## Results

| | Result |
|---|---|
| Polygons dated by Sentinel | **85 / 94** (9 show no clear change) |
| …with a clearing date | 62 |
| …with a radar (equipment) date | 76 |
| Clearing → radar gap | median **0 quarters** (n = 53; 22 exactly same quarter, 7 radar *before* clearing) |
| Embedding shows a clear change (local drop ≥ 0.05) | 41 / 94 |
| Embedding year within ±1 yr of Sentinel | **30 / 40** |
| NAIP-visible polygons whose Sentinel date fits (not later than the NAIP image) | 39 / 44 |
| Not-in-NAIP polygons dated after the latest NAIP | 19 / 24 |
| Flagged for manual review | 28 (10 embedding disagrees, 9 no Sentinel change, 5 + 5 NAIP conflicts) |

**Estimated build years (Sentinel):** 2018: 2 · 2019: 2 · 2020: 23 · 2021: 15 · 2022: 14 · 2023: 11 · 2024: 12 · 2025: 6. Most NAIP-visible sites date to 2020–2022, and most not-visible ones to 2023 or later, which is consistent.

## What it means

1. **Sentinel is the better dating tool.** It gives a date for 90% of polygons at quarterly resolution. The embedding only shows a clear change for 44%, and only to the year.
2. **When both give a date, they mostly agree** (30 / 40 within a year). That's independent support for both.
3. **Clearing and equipment can't be told apart in time.** The median gap is zero, and some sites show radar first. Treat the result as one "construction" date, not two stages.
4. **The NAIP cross-check mostly holds** (39/44 and 19/24). The 10 conflicts are the first sites to look at by eye.
5. **Classifier-missed sites aren't explained by recency.** Only 1 of 12 is dated 2024 or later; most were built in 2020–2022. They are smaller, though (median 500 m² vs 685 m²), so **size is the likelier cause**.

## Caveats

- Quarterly composites are dated by their start, so ±1 quarter is the real resolution.
- Sentinel-2 is only global from late 2018. Sites built before then show "no change".
- Sentinel-1 coverage is thinner in 2022–2024 (after Sentinel-1B failed), which weakens radar dates in that window.
- Thresholds (NDVI 0.15, brightness 0.02, VV 2 dB, z ≥ 2) were set by judgment, not tuned. Results near the thresholds could flip.
- The embedding/Sentinel agreement is measured on only the 40 polygons where both gave a date.
