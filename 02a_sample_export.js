// 02a — Sample embedding pixels ONCE and save them as an asset (run this, then use 02b).
// Uses ALL polygons (not just NAIP) and each pixel's LATEST available embedding year.
// Memory: every site only loads the embedding tiles and polygons within 1 km of it.

var POLYS = ee.FeatureCollection('projects/YOUR_PROJECT/assets/gateway_polygons');
var OUT_ASSET = 'projects/YOUR_PROJECT/assets/gateway_samples';
var EMB = ee.ImageCollection('GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL')
  .filterDate('2024-01-01', '2100-01-01');
var BUFFER_M = 1000;

// Optional batching if this still runs out of memory: 'all', 'naip', or 'not_naip'
var BATCH = 'all';

var sitePolys = POLYS;
if (BATCH === 'naip')     sitePolys = POLYS.filter(ee.Filter.eq('in_naip', 1));
if (BATCH === 'not_naip') sitePolys = POLYS.filter(ee.Filter.eq('in_naip', 0));

var samples = sitePolys.distinct('site_uid').map(function (f) {
  var uid = f.get('site_uid');
  var region = POLYS.filter(ee.Filter.eq('site_uid', uid)).geometry().buffer(BUFFER_M);

  // Only the few tiles covering this site; sorted so the NEWEST year ends up on top.
  var tiles = EMB.filterBounds(region).sort('system:time_start');
  var emb = tiles.mosaic();
  var embYear = tiles.map(function (img) {
    return ee.Image.constant(ee.Date(img.get('system:time_start')).get('year'))
      .toInt16().rename('emb_year').updateMask(img.select(0).mask());
  }).mosaic();

  // 1 = gateway, 0 = background, masked = 30 m guard band around any nearby polygon.
  var near = POLYS.filterBounds(region);
  var label = ee.Image(0).byte()
    .paint(near.map(function (p) { return p.buffer(30); }), 2)
    .paint(near, 1);
  label = label.updateMask(label.neq(2)).rename('class');

  return emb.addBands(embYear).addBands(label).stratifiedSample({
    numPoints: 0, classBand: 'class', region: region, scale: 10,
    classValues: [0, 1], classPoints: [60, 50], geometries: true, tileScale: 4
  }).map(function (s) { return s.set({site_uid: uid, name: f.get('name')}); });
}).flatten();

Export.table.toAsset({collection: samples, description: 'gateway_samples_' + BATCH,
                      assetId: OUT_ASSET + (BATCH === 'all' ? '' : '_' + BATCH)});
// Go to Tasks -> RUN. Nothing is printed here on purpose (printing would recompute everything).
