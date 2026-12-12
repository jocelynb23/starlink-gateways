// 01 — Re-check the "exists in the most recent NAIP image" claim inside GEE.
// Upload gateway_polygons.csv as a table asset first (geometry column = WKT).

var POLYS = ee.FeatureCollection('projects/YOUR_PROJECT/assets/gateway_polygons');
var NAIP  = ee.ImageCollection('USDA/NAIP/DOQQ');

// For every polygon: how many NAIP tiles cover it, which years, and the latest date in GEE.
var checked = POLYS.map(function (f) {
  var hits  = NAIP.filterBounds(f.geometry());
  var times = ee.List(hits.aggregate_array('system:time_start'));
  var latestMs = ee.Number(times.add(0).reduce(ee.Reducer.max()));   // 0 => no NAIP coverage
  var years = times.map(function (t) { return ee.Date(t).get('year'); }).distinct().sort();
  return f.set({
    gee_naip_n: hits.size(),
    gee_naip_years: years.join(','),
    gee_naip_latest_ms: latestMs,
    gee_naip_latest: ee.Date(latestMs).format('YYYY-MM-dd')
  });
});

// Of the polygons your coworker marked as visible: does GEE have a NEWER NAIP than the one he used?
// (His naip_item IDs look like Planetary Computer STAC IDs; the two catalogs can differ.)
var naipSet = checked.filter(ee.Filter.eq('in_naip', 1)).map(function (f) {
  var used = ee.Date(f.get('naip_date')).millis();
  return f.set('gee_has_newer', ee.Number(f.get('gee_naip_latest_ms')).gt(used.add(86400000)));
});
print('Marked-visible polygons where GEE has a newer NAIP:',
      naipSet.filter(ee.Filter.eq('gee_has_newer', 1)).aggregate_array('name'));

// Polygons NOT marked visible but that do have NAIP coverage (these are the "not built yet / not visible" calls).
print('Not-in-NAIP polygons that do have NAIP coverage:',
      checked.filter(ee.Filter.and(ee.Filter.eq('in_naip', 0), ee.Filter.gt('gee_naip_n', 0)))
             .aggregate_array('name'));

Export.table.toDrive({collection: checked, description: 'naip_check', fileFormat: 'CSV',
  selectors: ['poly_id', 'site_uid', 'name', 'in_naip', 'naip_date', 'gee_naip_n', 'gee_naip_years', 'gee_naip_latest']});

// ---- Eyeball one site: earliest vs latest NAIP ----
var SITE_NAME = 'Elbert, CO';
var site = POLYS.filter(ee.Filter.eq('name', SITE_NAME));
var tiles = NAIP.filterBounds(site.geometry()).sort('system:time_start');
print(SITE_NAME + ' NAIP dates:', tiles.aggregate_array('system:time_start')
  .map(function (t) { return ee.Date(t).format('YYYY-MM-dd'); }));
Map.centerObject(site, 18);
Map.addLayer(ee.Image(tiles.first()), {bands: ['R', 'G', 'B'], max: 255}, 'NAIP earliest', false);
Map.addLayer(ee.Image(tiles.sort('system:time_start', false).first()), {bands: ['R', 'G', 'B'], max: 255}, 'NAIP latest');
Map.addLayer(ee.Image().paint(site, 0, 2), {palette: ['yellow']}, 'polygons');
