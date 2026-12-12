// 02c — Build-year estimate from satellite embeddings (replaces Part A of 02_embeddings.js).
// For each polygon: year-over-year cosine similarity inside the polygon vs a ring around it.
// The year with the biggest LOCAL drop (inside minus ring) is the build-year estimate.
// Memory: each polygon only loads the embedding tiles that touch it.

var POLYS = ee.FeatureCollection('projects/YOUR_PROJECT/assets/gateway_polygons');
var EMB = ee.ImageCollection('GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL');
var YEARS = [2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025];
var RING_IN = 50, RING_OUT = 300;   // metres

var BANDS = [];
for (var b = 0; b < 64; b++) BANDS.push('A' + (b < 10 ? '0' : '') + b);
// Fully masked placeholder so a missing year (e.g. 2025 not yet released here) gives "no data", not an error.
var EMPTY = ee.Image(ee.Array(ee.List.repeat(0, 64))).arrayFlatten([BANDS]).toFloat().updateMask(0);

var table = POLYS.map(function (f) {
  var g = f.geometry();
  var region = g.buffer(RING_OUT);
  var ring = region.difference(g.buffer(RING_IN));
  var tiles = EMB.filterBounds(region);

  var emb = {};
  YEARS.forEach(function (y) {
    emb[y] = tiles.filter(ee.Filter.calendarRange(y, y, 'year'))
      .map(function (i) { return i.toFloat(); })
      .merge(ee.ImageCollection([EMPTY])).mosaic();
  });

  var yrs = YEARS.slice(1);
  var sim = ee.Image.cat(yrs.map(function (y) {
    return emb[y].multiply(emb[y - 1]).reduce(ee.Reducer.sum()).rename('sim_' + y);
  })).unmask(2);   // 2 = no data that year

  var inside  = sim.reduceRegion({reducer: ee.Reducer.mean(), geometry: g,    scale: 10, maxPixels: 1e8});
  var outside = sim.reduceRegion({reducer: ee.Reducer.mean(), geometry: ring, scale: 10, maxPixels: 1e8});
  var contrast = ee.List(yrs.map(function (y) {
    return inside.getNumber('sim_' + y).subtract(outside.getNumber('sim_' + y));
  }));
  var minC = contrast.reduce(ee.Reducer.min());

  var props = {poly_id: f.get('poly_id'), name: f.get('name'),
               est_build_year: ee.List(yrs).get(contrast.indexOf(minC)), est_local_drop: minC};
  yrs.forEach(function (y) {
    props['sim_' + y] = inside.get('sim_' + y);
    props['ring_sim_' + y] = outside.get('sim_' + y);
  });
  return ee.Feature(null, props);
});

var cols = ['poly_id', 'name', 'est_build_year', 'est_local_drop'];
YEARS.slice(1).forEach(function (y) { cols.push('sim_' + y, 'ring_sim_' + y); });
Export.table.toDrive({collection: table, description: 'emb_change_timing', fileFormat: 'CSV', selectors: cols});
// Tasks tab -> RUN. Values of 2 in sim_ columns mean "no embedding for that year".
