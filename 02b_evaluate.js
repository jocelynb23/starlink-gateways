// 02b — Evaluate the presence classifier from the saved samples (cheap; rerun freely).
// Every site is tested exactly once per seed (K-fold grouped by site), repeated for several seeds.
// All predictions come back in ONE request; the metrics are computed in your browser.

var S = ee.FeatureCollection('projects/YOUR_PROJECT/assets/gateway_samples');
var K = 4;                     // folds
var SEEDS = [1, 2, 3];         // repeats with different site splits
var TREES = 100;
var THRESHOLDS = [0.1, 0.2, 0.3, 0.4, 0.5];
var SITE_T = 0.3;              // threshold for the site-level summary

var BANDS = [];
for (var b = 0; b < 64; b++) BANDS.push('A' + (b < 10 ? '0' : '') + b);

var sites = S.distinct('site_uid').select(['site_uid']);
var parts = [];
SEEDS.forEach(function (seed) {
  var folded = sites.randomColumn('r', seed);
  for (var k = 0; k < K; k++) {
    var ids = folded.filter(ee.Filter.and(ee.Filter.gte('r', k / K), ee.Filter.lt('r', (k + 1) / K)))
                    .aggregate_array('site_uid');
    var train = S.filter(ee.Filter.inList('site_uid', ids).not());
    var test  = S.filter(ee.Filter.inList('site_uid', ids));
    var clf = ee.Classifier.smileRandomForest({numberOfTrees: TREES, seed: seed})
      .setOutputMode('PROBABILITY').train(train, 'class', BANDS);
    parts.push(test.classify(clf, 'prob').map(function (f) { return f.set({seed: seed, fold: k}); }));
  }
});

ee.FeatureCollection(parts).flatten()
  .reduceColumns(ee.Reducer.toList(6), ['seed', 'fold', 'site_uid', 'name', 'class', 'prob'])
  .get('list')
  .evaluate(function (rows, err) {
    if (err) { print('Error:', err); return; }

    function median(a) { a = a.slice().sort(function (x, y) { return x - y; });
      return a.length ? a[Math.floor(a.length / 2)] : NaN; }
    function range(a) { return a.length ? Math.min.apply(null, a).toFixed(2) + '–' +
      Math.max.apply(null, a).toFixed(2) : 'n/a'; }

    // ---- Pixel level: spread across all seed×fold test sets ----
    var groups = {};
    rows.forEach(function (r) { var g = r[0] + '_' + r[1]; (groups[g] = groups[g] || []).push(r); });
    print('PIXEL LEVEL (median and range over ' + Object.keys(groups).length + ' test folds)');
    THRESHOLDS.forEach(function (t) {
      var P = [], R = [], F = [];
      Object.keys(groups).forEach(function (g) {
        var tp = 0, fp = 0, fn = 0, tn = 0;
        groups[g].forEach(function (r) {
          var pred = r[5] >= t;
          if (r[4] === 1) { if (pred) tp++; else fn++; } else { if (pred) fp++; else tn++; }
        });
        if (tp + fp) P.push(tp / (tp + fp));
        if (tp + fn) R.push(tp / (tp + fn));
        if (fp + tn) F.push(fp / (fp + tn));
      });
      print('  t=' + t + '  precision ' + median(P).toFixed(2) + ' (' + range(P) + ')' +
            '  recall ' + median(R).toFixed(2) + ' (' + range(R) + ')' +
            '  false-pos rate ' + median(F).toFixed(2) + ' (' + range(F) + ')');
    });

    // ---- Site level at SITE_T ----
    // detected = at least one gateway pixel >= t; false hits = background samples >= t (out of ~60)
    var site = {};
    rows.forEach(function (r) {
      var key = r[0] + '|' + r[2];
      var s = site[key] = site[key] || {name: r[3], seed: r[0], maxGw: -1, nGw: 0, falseHits: 0};
      if (r[4] === 1) { s.nGw++; s.maxGw = Math.max(s.maxGw, r[5]); }
      else if (r[5] >= SITE_T) s.falseHits++;
    });
    var perSeedRate = {}, falseHits = [], missed = {};
    Object.keys(site).forEach(function (k) {
      var s = site[k];
      if (s.nGw === 0) return;                       // polygon too small to yield a pixel
      var det = s.maxGw >= SITE_T;
      var ps = perSeedRate[s.seed] = perSeedRate[s.seed] || {det: 0, n: 0};
      ps.n++; if (det) ps.det++; else missed[s.name] = (missed[s.name] || 0) + 1;
      falseHits.push(s.falseHits);
    });
    print('SITE LEVEL at t=' + SITE_T);
    Object.keys(perSeedRate).forEach(function (sd) {
      var ps = perSeedRate[sd];
      print('  seed ' + sd + ': detected ' + ps.det + ' / ' + ps.n + ' sites');
    });
    print('  background false hits per site: median ' + median(falseHits) + ', max ' +
          Math.max.apply(null, falseHits) + ' (out of ~60 sampled)');
    var always = Object.keys(missed).filter(function (n) { return missed[n] === SEEDS.length; });
    print('  missed in every seed:', always.join('; ') || 'none');
    var noPix = {};
    Object.keys(site).forEach(function (k) { if (site[k].nGw === 0) noPix[site[k].name] = 1; });
    print('  sites with no gateway pixel sampled (too small):', Object.keys(noPix).join('; ') || 'none');
  });
