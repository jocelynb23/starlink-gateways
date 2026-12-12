# Checking the Sentinel build dates against FCC filings

Run 2026-11-29. Scripts: `scripts/fcc_starlink_gateways.py` (FCC public-notice scraper), `scripts/05_fcc_compare.py`, `scripts/06_fcc_calibrate.py`.
Tables: `data/fcc/locations.csv`, `results/fcc_dating_check.csv`, `results/fcc_calibration.csv`, `results/fcc_calibration_summary.csv`. Figures: `figures/fcc_vs_sentinel.png`, `figures/fcc_error_hist.png`.

## FCC data

- Scanned FCC document IDs 359000–427581 (Sept 2019 to now): **680 Satellite Communications Services public notices**. Every ID resolved.
- Those give **250 SpaceX ground stations**: 193 granted, 42 pending, 15 STA-only. 242 have an STA date.
- **78 of our 94 polygons** match an FCC station within 1 km, and 77 have both a filing and an STA date. The other 16 are outside the US or unmatched.
- FCC dates used:
  - **first_filed:** license application.
  - **first STA:** first request to operate early. This is the best public "ready to operate" date. No construction certificates are public.
  - **window:** first_filed − 12 months to first STA + 6 months. Construction should fall inside it.
- Scraper fixes made for this run:
  - STA entries without coordinates now keep their dates. Before, all of them were dropped.
  - Filing dates come from the file number (`SES-LIC-20190405-…`). 80% of notice entries omit "Date Filed", and the old fallback, the notice's publication date, ran a median of 1 month and up to 3.5 years late.

## Results (77 FCC-matched polygons)

Error = Sentinel date (quarter middle) − first STA, in months.

| Method | Dated | Inside FCC window (of dated) | Within ±1 quarter of STA (of dated) | Median \|error\| | 10th–90th pct error |
|---|---|---|---|---|---|
| Current `scripts/date_gateways.py` | 68 (88%) | 57% | 43% | 7.4 mo | −12 to +41 mo |
| Thresholds tuned to FCC (5-fold CV) | 71 (92%) | 52% | 39% | 7.8 mo | −21 to +39 mo |
| Earliest significant step, not the largest | 68 (88%) | 66% | 43% | 6.2 mo | −29 to +19 mo |
| Earliest step, nothing before 2019-04 | 67 (87%) | 66% | 45% | 5.9 mo | −13 to +38 mo |
| **Step search limited to the FCC window** | 57 (74%) | 100% (by construction) | **61%** | **3.6 mo** | **−10 to +5 mo** |

Paired bootstrap, FCC window vs current, over all 77 polygons with undated counted as misses: within ±1 quarter **+8 points (95% CI +3 to +14)**, inside window **+23 points (+14 to +32)**. The earliest-step variants gain in-window share (+6 to +8 points, CI barely above 0) but no ±1-quarter accuracy.

## What it means

1. **The current dates are less certain than we claimed.** `docs/dating_results.md` says "±1 quarter is the real resolution." Against FCC dates, only 43% of dated sites land within a quarter of the first STA. The median miss is about 7 months, and the errors skew late, with 10% landing more than 3 years after the STA. That's the honest error bar for sites without FCC data (Australia, NZ and others).
2. **Tuning the thresholds doesn't help.** Out of sample, the tuned settings do no better, and each cross-validation fold picked different values. The thresholds aren't the problem; which step the detector picks is.
3. **The FCC window is the real gain, for US sites.** Searching only inside the paperwork window roughly halves the median error (7.4 → 3.6 months), raises within-a-quarter from 43% to 61%, and turns the 41-month late tail into 5 months. It costs coverage: 11 sites have no significant step inside their window and get no date. Those are the ones to inspect by eye. Part of this gain is circular, since the window comes from the FCC dates. The non-circular part is that, inside the window, Sentinel picks a quarter close to the STA.
4. **The early outliers are confirmed artifacts.** Douglas WY, Cal-Nev-Ari NV, Centennial CO, Surrency GA and Broadview IL all date 1–6 years before SpaceX filed for those sites.
5. **Part of the late tail is real expansion.** 7 of the 19 sites dated more than a year after their first STA fall within 2 months of a new license, modification or amendment filing at that station, against 3 expected by chance (permutation p ≈ 0.02). Examples: Bandon OR, Lockport NY, Beekmantown NY, Bellingham WA, Conrad MT (3 polygons, 2022/23/24). Those polygons are probably later pads, so comparing them to the station's *first* STA overstates the error. Other late dates are detector errors: 5 late sites are already visible in NAIP before their Sentinel date (e.g. Roll AZ, Inman KS, Panaca NV).
6. **Which signal tracks the FCC date best:** NDVI clearing (50% within ±1 quarter, n=36), then radar (43%, n=61), then brightness (33%, n=42). The radar step typically comes about 4 months *after* the first STA.

## Suggested changes to `scripts/date_gateways.py`

- US sites: report the FCC-windowed date plus the window itself. Flag sites with no step in the window for manual review.
- Match each polygon to the FCC filing (LIC/MOD/AMD) nearest its date, not just the station's first STA, so expansion pads are judged against their own paperwork.
- Non-US sites: keep the current method, but replace "±1 quarter" with the measured error bar: median about 7 months, 80% of dates between −12 and +41 months of operation start.
- Drop or flag any date before 2019-04. No Starlink gateway existed then.

## Caveats

- FCC dates are paperwork. A pad can be built well before its first STA, so "within ±1 quarter of STA" understates true accuracy somewhat.
- n = 77, so differences of a few points between methods are noise. Use the bootstrap intervals above.
- FCC stations within 200 m are merged, so multi-pad sites share one first STA (see point 5).
