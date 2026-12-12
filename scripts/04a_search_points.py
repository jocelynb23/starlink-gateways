"""
04a_search_points.py — Build the list of places to search, with leave-sites-out folds.

One row per search circle:
  * every site's listed coordinate (FCC filing, or OSM when there is no FCC point)
  * plus the third-party tracker coordinate when it is > TRACKER_FAR_M from the listed one
    (read from the labeling tool's embedded data, if the HTML file is given)

Sites with a drawn polygon ("truth" sites) get a fold number per seed. In 04b_search.js, the
classifier that searches a site never saw that site's pixels. Sites without a polygon get
fold -1 and are searched by a classifier trained on every truth site.

Usage:
  python 04a_search_points.py [path/to/gateway_checker.html]
Output:
  search_points.csv  -> upload to GEE as a table asset (no geometry column needed)
"""

import json
import re
import sys

import numpy as np
import pandas as pd

LABELS_CSV = "data/labels/gateway_labels_2026-11-02.csv"
POLY_CSV = "data/labels/gateway_polygons.csv"
OUT_CSV = "results/search_points.csv"

RADIUS_M = 500  # search circle radius; FCC offsets for found sites are <= 213 m
TRACKER_FAR_M = 2000  # also search around the tracker point when it is this far away
K = 4  # folds
SEEDS = [1, 2, 3]


def tracker_coords(html_path):
    """Pull lat_hf / lon_hf / hf_match_m out of the labeling tool's `const SITES = [...]`."""
    text = open(html_path, encoding="utf-8").read()
    m = re.search(r"const SITES\s*=\s*(\[.*?\]);\s*$", text, re.M)
    if not m:
        raise ValueError("Could not find `const SITES = [...]` in " + html_path)
    s = pd.DataFrame(json.loads(m.group(1)))
    return s[["site_uid", "lat_hf", "lon_hf", "hf_match_m"]]


labels = pd.read_csv(LABELS_CSV)
truth_sites = set(pd.read_csv(POLY_CSV)["site_uid"])

base = labels[labels["coord_precision"] != "city_centroid"].copy()  # no usable point to search around
base["center_source"] = base["coord_precision"].str.replace("exact_", "", regex=False)
base["lat"], base["lon"] = base["listed_lat"], base["listed_lon"]
points = [base]

if len(sys.argv) > 1:
    hf = tracker_coords(sys.argv[1])
    far = base.merge(hf, on="site_uid")
    far = far[far["hf_match_m"] > TRACKER_FAR_M].copy()
    far["center_source"] = "tracker"
    far["lat"], far["lon"] = far["lat_hf"], far["lon_hf"]
    points.append(far)
    print(f"Added {len(far)} tracker search points (> {TRACKER_FAR_M} m from the listed point)")

pts = pd.concat(points, ignore_index=True)
pts["point_id"] = pts["site_uid"] + "_" + pts["center_source"]
pts["radius_m"] = RADIUS_M
pts["has_truth"] = pts["site_uid"].isin(truth_sites).astype(int)
# Where the gateway was clicked in the labeling tool, so 04b can check if a blob contains it.
# GEE can't hold empty numbers well, so sites without a click get has_click = 0 and 0, 0.
pts["has_click"] = pts["gw_lat"].notna().astype(int)
pts["click_lat"] = pts["gw_lat"].fillna(0)
pts["click_lon"] = pts["gw_lon"].fillna(0)

# Folds are assigned per SITE, so a site's FCC and tracker points always share a fold.
truth_uids = np.array(sorted(truth_sites & set(pts["site_uid"])))
for seed in SEEDS:
    rng = np.random.default_rng(seed)
    folds = dict(zip(rng.permutation(truth_uids), np.arange(len(truth_uids)) % K))
    pts[f"fold_s{seed}"] = pts["site_uid"].map(folds).fillna(-1).astype(int)

cols = ["point_id", "site_uid", "name", "kind", "status", "verdict", "center_source", "lat", "lon",
        "radius_m", "has_truth", "has_click", "click_lat", "click_lon"] +[f"fold_s{s}" for s in SEEDS]
pts[cols].to_csv(OUT_CSV, index=False)

print(f"Wrote {OUT_CSV}: {len(pts)} search points, {pts['site_uid'].nunique()} sites "
      f"({len(truth_uids)} with polygons, split into {K} folds x {len(SEEDS)} seeds)")
print(pts.groupby(["center_source", "has_truth"]).size().rename("points").to_string())
