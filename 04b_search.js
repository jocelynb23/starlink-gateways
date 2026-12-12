// 04b — Search a circle around each listed coordinate for the gateway, with leave-sites-out training.
// Inputs:  gateway_samples (from 02a), gateway_polygons, search_points (from 04a_search_points.py;
//          upload the CSV as a table asset, no geometry column needed).
// Output:  search_candidates_s<SEED>.csv in Drive -> analyse with 04c_search_results.py.
// Run once per SEED (1, 2, 3). Each run: K classifiers, one per fold, each trained WITHOUT the
// sites it searches; plus one classifier trained on all sites for points with no polygon (fold -1).
//
// Per search circle it scores every pixel with the gateway probability (latest embedding year),
// groups pixels with prob >= T into connected blobs (= candidates), and records for each blob its
// probability, its embedding change since BASE_YEAR (1 - cosine similarity), and whether it
// touches a known polygon. Ranking happens in Python, so thresholds can be changed without rerunning.

var POLYS  = ee.FeatureCollection('projects/YOUR_PROJECT/assets/gateway_polygons');
var S      = ee.FeatureCollection('projects/YOUR_PROJECT/assets/gateway_samples');
var POINTS = ee.FeatureCollection('projects/YOUR_PROJECT/assets/search_points');

var SEED = 1;                 // 1, 2 or 3: picks the fold_s<SEED> column; run once for each
var K = 4;                    // must match 04a
var TREES = 100;
var T = 0.3;                  // pixel probability that makes a pixel part of a candidate
var CLAIM_M = 150;            // "is there a gateway at the claimed spot?" radius
var BASE_YEAR = 2019;         // "recently built" = embedding changed since this year
var MAX_CANDIDATES = 30;      // keep the top N blobs per circle (by max probability)

// Optional: search only some points while testing, e.g. ee.Filter.eq('has_truth', 1)
var POINT_FILTER = null;

var EMB = ee.ImageCollection('GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL');
var EMB_NEW = EMB.filterDate('2024-01-01', '2100-01-01');    // same "latest year" rule as 02a
var EMB_BASE = EMB.filter(ee.Filter.calendarRange(BASE_YEAR, BASE_YEAR, 'year'));

var BANDS = [];
for (var b = 0; b < 64; b++) BANDS.push('A' + (b < 10 ? '0' : '') + b);

var foldCol = 'fold_s' + SEED;
var points = POINT_FILTER ? POINTS.filter(POINT_FILTER) : POINTS;

function searchPoint(clf, fold) {
  return function (pt) {
    pt = ee.Feature(pt);
    var uid = pt.get('site_uid');
    var center = ee.Geometry.Point([pt.getNumber('lon'), pt.getNumber('lat')]);
    var circle = center.buffer(pt.getNumber('radius_m'));

    // Only the embedding tiles that touch this circle; newest year on top.
    var latest = EMB_NEW.filterBounds(circle).sort('system:time_start').mosaic().select(BANDS);
    var base = EMB_BASE.filterBounds(circle).mosaic().select(BANDS);

    var prob = latest.classify(clf, 'prob');
    // Embeddings are unit length, so the dot product is the cosine similarity.
    var change = ee.Image(1).subtract(latest.multiply(base).reduce(ee.Reducer.sum())).rename('change');
    var stack = prob.addBands(change);

    // Candidates: connected blobs of pixels with prob >= T.
    var blobs = prob.gte(T).selfMask().rename('hot').reduceToVectors({
      geometry: circle, scale: 10, geometryType: 'polygon', eightConnected: true,
      labelProperty: 'hot', maxPixels: 1e9, tileScale: 4
    });   // each blob gets a 'count' property = number of pixels
    var nBlobs = blobs.size();

    var cands = stack.reduceRegions({
      collection: blobs, scale: 10, tileScale: 4,
      reducer: ee.Reducer.mean().combine(ee.Reducer.max(), '', true)
    }).sort('prob_max', false).limit(MAX_CANDIDATES);

    var ownPolys = POLYS.filter(ee.Filter.eq('site_uid', uid));
    // Where the gateway was clicked in the labeling tool (has_click = 0 when there is none).
    var hasClick = ee.Number(pt.get('has_click')).eq(1);
    var click = ee.Geometry.Point([pt.getNumber('click_lon'), pt.getNumber('click_lat')]);
    var common = {
      point_id: pt.get('point_id'), site_uid: uid, seed: SEED, fold: fold,
      center_source: pt.get('center_source'), has_truth: pt.get('has_truth')
    };

    var candRows = cands.map(function (c) {
      var cen = c.geometry().centroid(1);
      var xy = cen.coordinates();
      var touching = POLYS.filterBounds(c.geometry());
      return ee.Feature(null, common).set({
        row_type: 'candidate',
        cand_lat: xy.get(1), cand_lon: xy.get(0), dist_m: cen.distance(center, 1),
        n_pix: c.get('count'),
        prob_mean: c.get('prob_mean'), prob_max: c.get('prob_max'),
        change_mean: c.get('change_mean'), change_max: c.get('change_max'),
        hits_own: touching.filter(ee.Filter.eq('site_uid', uid)).size(),
        hits_other: touching.filter(ee.Filter.neq('site_uid', uid)).size(),
        // 0 = the click is inside this blob; -1 = no click for this site
        click_dist_m: ee.Algorithms.If(hasClick, c.geometry().distance(click, 1), -1)
      });
    });

    // One summary row per circle: the claimed spot, and whether the truth is inside the circle at all.
    var claim = stack.reduceRegion({
      reducer: ee.Reducer.max(), geometry: center.buffer(CLAIM_M), scale: 10, maxPixels: 1e8, tileScale: 4
    });
    var summary = ee.Feature(null, common).set({
      row_type: 'circle',
      claim_prob_max: claim.get('prob'), claim_change_max: claim.get('change'),
      n_candidates: nBlobs,
      own_in_circle: ownPolys.filterBounds(circle).size(),
      own_dist_m: ee.Algorithms.If(ownPolys.size().gt(0),
                                   ownPolys.geometry().distance(center, 1), -1)
    });

    return candRows.merge(ee.FeatureCollection([summary]));
  };
}

var parts = [];
for (var k = -1; k < K; k++) {
  var pts = points.filter(ee.Filter.eq(foldCol, k));
  // Hold out every site in this fold. For k = -1 those sites have no samples, so this trains on all.
  var held = pts.aggregate_array('site_uid');
  var clf = ee.Classifier.smileRandomForest({numberOfTrees: TREES, seed: SEED})
    .setOutputMode('PROBABILITY')
    .train(S.filter(ee.Filter.inList('site_uid', held).not()), 'class', BANDS);
  parts.push(pts.map(searchPoint(clf, k)).flatten());
}

var COLS = ['row_type', 'point_id', 'site_uid', 'center_source', 'has_truth', 'seed', 'fold',
            'cand_lat', 'cand_lon', 'dist_m', 'n_pix', 'prob_mean', 'prob_max',
            'change_mean', 'change_max', 'hits_own', 'hits_other', 'click_dist_m',
            'claim_prob_max', 'claim_change_max', 'n_candidates', 'own_in_circle', 'own_dist_m'];

Export.table.toDrive({collection: ee.FeatureCollection(parts).flatten(),
                      description: 'search_candidates_s' + SEED, fileFormat: 'CSV', selectors: COLS});
// Tasks -> RUN. If it runs out of memory, set POINT_FILTER (e.g. one fold or center_source at a time)
// and export several smaller files; 04c reads every search_candidates_*.csv in the folder.

// ---- Quick look at one circle (uses the all-sites classifier, so it is NOT a held-out test) ----
var LOOK = 'Blountsville, AL';
var lookPt = ee.Feature(POINTS.filter(ee.Filter.eq('name', LOOK)).first());
var lookC = ee.Geometry.Point([lookPt.getNumber('lon'), lookPt.getNumber('lat')]);
var clfAll = ee.Classifier.smileRandomForest({numberOfTrees: TREES, seed: SEED})
  .setOutputMode('PROBABILITY').train(S, 'class', BANDS);
var lookLatest = EMB_NEW.filterBounds(lookC.buffer(1000)).sort('system:time_start').mosaic().select(BANDS);
var lookBase = EMB_BASE.filterBounds(lookC.buffer(1000)).mosaic().select(BANDS);
Map.centerObject(lookC, 16);
Map.addLayer(lookLatest.classify(clfAll, 'prob').clip(lookC.buffer(500)),
             {min: 0, max: 1, palette: ['000000', 'ffff00', 'ff0000']}, 'gateway probability');
Map.addLayer(ee.Image(1).subtract(lookLatest.multiply(lookBase).reduce('sum')).clip(lookC.buffer(500)),
             {min: 0, max: 1, palette: ['000000', '00ffff']}, 'change since ' + BASE_YEAR, false);
Map.addLayer(ee.Image().paint(POLYS.filterBounds(lookC.buffer(500)), 0, 2), {palette: ['white']}, 'polygons');
Map.addLayer(lookC, {color: 'blue'}, 'listed point');
