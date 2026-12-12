# Mapping where and when Starlink gateways were built

Code and data for the AAEC 5544 final project report
*"Mapping where and when Starlink gateways were built using aerial photographs, radar, and satellite imagery"*
by Aatif Dar and Jocelyn Bliton (Virginia Tech, 2026).

This repository covers the **ground-truth labels**, the **build-date estimation (backdating)** with
Sentinel-1/2, and its **validation** against NAIP imagery and FCC filings. The two-stage YOLO11
gateway detector and the state/nationwide scans live in a separate repository: **TODO link**.

## Pipeline

Scripts are numbered in the order they run. Every Python script reads and writes files in the
repository folder; the `.js` scripts run in the [Google Earth Engine Code Editor](https://code.earthengine.google.com/)
and export CSVs to Google Drive, which you then download into this folder.

| Step | Script | Where | Reads | Writes |
|---|---|---|---|---|
| 0 | `fcc_starlink_gateways.py` | Python | FCC public notices (docs.fcc.gov) | `fcc_out/filings.csv`, `fcc_out/locations.csv`, `fcc_out/locations.geojson` |
| 1 | `01_naip_check.js` | GEE | `gateway_polygons.csv` (as a GEE table asset) | `naip_check.csv` |
| 2a | `02a_sample_export.js` | GEE | polygons | embedding samples (GEE asset) |
| 2b | `02b_evaluate.js` | GEE | samples | presence-classifier metrics (embedding baseline) |
| 2c | `02c_build_year.js` | GEE | polygons | `emb_change_timing.csv` (embedding build year) |
| 3 | `03_sentinel.js` | GEE | polygons | `sentinel_in_vs_ring_quarterly.csv` |
| — | `date_gateways.py` | Python | outputs of 1, 2c, 3 + `gateway_polygons.csv` | `build_dates.csv`, `build_timeline.png`, `flagged_sites.png` |
| 4a | `04a_search_points.py` | Python | `gateway_labels_2026-11-02.csv`, `gateway_polygons.csv` | `search_points.csv` |
| 4b | `04b_search.js` | GEE | samples, polygons, search points | `search_candidates_s{1,2,3}.csv` |
| 4c | `04c_search_results.py` | Python | 4a/4b outputs + labels | `search_metrics.csv`, `search_answers.csv`, `search_maps.png` |
| 5 | `05_fcc_compare.py` | Python | `build_dates.csv`, `fcc_out/locations.csv` | `fcc_dating_check.csv`, `fcc_vs_sentinel.png` |
| 6 | `06_fcc_calibrate.py` | Python | Sentinel table, `build_dates.csv`, `fcc_out/locations.csv` | `fcc_calibration.csv`, `fcc_calibration_summary.csv`, `fcc_error_hist.png` |
| 7 | `07_s1_site_figure.js` | GEE | polygons | `s1_site_timeseries.csv` |

`slide*_figs.py` / `slide_*.py` redraw the figures used in the presentation and report
(`fig_*.png`) from the CSVs above.

Write-ups of the results: [`dating_results.md`](dating_results.md) (dating method and checks) and
[`fcc_results.md`](fcc_results.md) (comparison with FCC filings).

### Running

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python date_gateways.py
python 05_fcc_compare.py
python 06_fcc_calibrate.py
```

For the Earth Engine scripts, upload `gateway_polygons.csv` as a table asset (geometry column is WKT)
and replace `YOUR_PROJECT` in each script with your Earth Engine project.

## Dating method in brief

For each gateway polygon and each quarter, we take a cloud-masked median Sentinel-2 composite and a
Sentinel-1 composite and compute *inside the polygon minus a 50–300 m ring around it*. A build date is
the quarter with the largest sustained step (mean of the next 4 quarters minus the previous 4) in the
expected direction — NDVI down or visible brightness up (clearing), VV backscatter up (equipment) —
that passes a fixed size threshold and is at least 2× the pre-step noise. We use the clearing date
when there is one and the radar date otherwise. See `date_gateways.py` for the exact settings.

## Data files

| File | Contents |
|---|---|
| `gateway_labels_2026-11-02.csv` | Candidate sites and our manual labels |
| `gateway_polygons.csv` | Hand-drawn gateway outlines (WKT) |
| `build_dates.csv` | Estimated build quarter per polygon, with NAIP/embedding checks and flags |
| `fcc_dating_check.csv` | Build dates matched to FCC stations and filing dates |
| `fcc_out/` | Scraped FCC SpaceX ground-station filings and locations |

## Data sources

- **NAIP** aerial imagery — USDA / USGS EROS, via Google Earth Engine.
- **Sentinel-1 and Sentinel-2** — Copernicus / ESA, via Google Earth Engine.
- **FCC** Satellite Communications Services public notices (docs.fcc.gov).
- **Starlink Ground Stations & Points of Presence** — juliensimon, Hugging Face (CC-BY-4.0):
  <https://huggingface.co/datasets/juliensimon/starlink-ground-stations>

## License

TODO: choose a license (e.g. MIT for the code, CC-BY-4.0 for the labels).
