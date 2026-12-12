# Mapping where and when Starlink gateways were built

Code and data for the AAEC 5544 final project report
*"Mapping where and when Starlink gateways were built using aerial photographs, radar, and satellite imagery"*
by Aatif Dar and Jocelyn Bliton (Virginia Tech, 2026).

This repository covers the **ground-truth labels**, the **build-date estimation (backdating)** with
Sentinel-1/2, and its **validation** against NAIP imagery and FCC filings. The two-stage YOLO11
gateway detector and the state/nationwide scans live in a separate repository: **TODO link**.

## Repository layout

```
gee/                 Google Earth Engine scripts (.js), run in the Code Editor
scripts/             Python pipeline (FCC scraper, dating, search, FCC comparison)
  figures/           Scripts that redraw the presentation/report figures
data/
  labels/            Hand-made inputs: site labels and gateway polygons
  fcc/               Scraped FCC ground-station filings and locations
  gee_exports/       CSVs exported from the Earth Engine scripts
results/             Tables produced by the Python scripts
figures/             Diagnostic figures from the pipeline
  slides/            Figures used in the presentation and report
docs/                Write-ups of the results
```

## Pipeline

Scripts are numbered in the order they run. **Run every Python script from the repository root**
(e.g. `python scripts/date_gateways.py`); paths inside the scripts are relative to it. The `.js`
scripts run in the [Google Earth Engine Code Editor](https://code.earthengine.google.com/) and export
CSVs to Google Drive; download them into `data/gee_exports/`.

| Step | Script | Where | Reads | Writes |
|---|---|---|---|---|
| 0 | `scripts/fcc_starlink_gateways.py` | Python | FCC public notices (docs.fcc.gov) | `data/fcc/filings.csv`, `data/fcc/locations.csv`, `data/fcc/locations.geojson` |
| 1 | `gee/01_naip_check.js` | GEE | `data/labels/gateway_polygons.csv` (as a GEE table asset) | `data/gee_exports/naip_check.csv` |
| 2a | `gee/02a_sample_export.js` | GEE | polygons | embedding samples (GEE asset) |
| 2b | `gee/02b_evaluate.js` | GEE | samples | presence-classifier metrics (embedding baseline) |
| 2c | `gee/02c_build_year.js` | GEE | polygons | `data/gee_exports/emb_change_timing.csv` (embedding build year) |
| 3 | `gee/03_sentinel.js` | GEE | polygons | `data/gee_exports/sentinel_in_vs_ring_quarterly.csv` |
| — | `scripts/date_gateways.py` | Python | outputs of 1, 2c, 3 + `data/labels/gateway_polygons.csv` | `results/build_dates.csv`, `figures/build_timeline.png`, `figures/flagged_sites.png` |
| 4a | `scripts/04a_search_points.py` | Python | `data/labels/gateway_labels_2026-11-02.csv`, `data/labels/gateway_polygons.csv` | `results/search_points.csv` |
| 4b | `gee/04b_search.js` | GEE | samples, polygons, search points | `data/gee_exports/search_candidates_s{1,2,3}.csv` |
| 4c | `scripts/04c_search_results.py` | Python | 4a/4b outputs + labels | `results/search_metrics.csv`, `results/search_answers.csv`, `figures/search_maps.png` |
| 5 | `scripts/05_fcc_compare.py` | Python | `results/build_dates.csv`, `data/fcc/locations.csv` | `results/fcc_dating_check.csv`, `figures/fcc_vs_sentinel.png` |
| 6 | `scripts/06_fcc_calibrate.py` | Python | Sentinel table, `results/build_dates.csv`, `data/fcc/locations.csv` | `results/fcc_calibration.csv`, `results/fcc_calibration_summary.csv`, `figures/fcc_error_hist.png` |
| 7 | `gee/07_s1_site_figure.js` | GEE | polygons | `data/gee_exports/s1_site_timeseries.csv` |

The scripts in `scripts/figures/` redraw the presentation and report figures
(`figures/slides/`) from the CSVs above.

Write-ups of the results: [`docs/dating_results.md`](docs/dating_results.md) (dating method and checks) and
[`docs/fcc_results.md`](docs/fcc_results.md) (comparison with FCC filings).

### Running

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/date_gateways.py
python scripts/05_fcc_compare.py
python scripts/06_fcc_calibrate.py
```

For the Earth Engine scripts, upload `data/labels/gateway_polygons.csv` as a table asset (geometry column is WKT)
and replace `YOUR_PROJECT` in each script with your Earth Engine project.

## Dating method in brief

For each gateway polygon and each quarter, we take a cloud-masked median Sentinel-2 composite and a
Sentinel-1 composite and compute *inside the polygon minus a 50–300 m ring around it*. A build date is
the quarter with the largest sustained step (mean of the next 4 quarters minus the previous 4) in the
expected direction — NDVI down or visible brightness up (clearing), VV backscatter up (equipment) —
that passes a fixed size threshold and is at least 2× the pre-step noise. We use the clearing date
when there is one and the radar date otherwise. See `scripts/date_gateways.py` for the exact settings.

## Data files

| File | Contents |
|---|---|
| `data/labels/gateway_labels_2026-11-02.csv` | Candidate sites and our manual labels |
| `data/labels/gateway_polygons.csv` | Hand-drawn gateway outlines (WKT) |
| `results/build_dates.csv` | Estimated build quarter per polygon, with NAIP/embedding checks and flags |
| `results/fcc_dating_check.csv` | Build dates matched to FCC stations and filing dates |
| `data/fcc/` | Scraped FCC SpaceX ground-station filings and locations |

## Data sources

- **NAIP** aerial imagery — USDA / USGS EROS, via Google Earth Engine.
- **Sentinel-1 and Sentinel-2** — Copernicus / ESA, via Google Earth Engine.
- **FCC** Satellite Communications Services public notices (docs.fcc.gov).
- **Starlink Ground Stations & Points of Presence** — juliensimon, Hugging Face (CC-BY-4.0):
  <https://huggingface.co/datasets/juliensimon/starlink-ground-stations>

## License

TODO: choose a license (e.g. MIT for the code, CC-BY-4.0 for the labels).
