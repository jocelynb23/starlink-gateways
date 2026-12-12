// 07 — Data for the Sentinel-1 slide (slide 15): one site, inside the polygon vs the ring around it.
// Exports two files to Google Drive; download both into the project folder, then run slide15_figs.py.
//   s1_site_timeseries.csv  every Sentinel-1 pass: mean VV (dB) inside the polygon and in the 50–300 m ring
//   s1_site_picture.tif     aerial photo of the site with the polygon (yellow) and ring (white) drawn on

var POLYS = ee.FeatureCollection('projects/remote-sensing-jb/assets/gateway_polygons');
var SITE_NAME = 'Bellingham, WA';   // <-- set to the gateway shown on slides 14-15 (the 'name' column)
var POLY_ID = '';                   // optional: one poly_id, if the site has several pads
var START = '2021-07-01', END = '2026-11-01';
var RING_IN = 50, RING_OUT = 300;   // metres, same as 02c / 03

var site = POLY_ID ? POLYS.filter(ee.Filter.eq('poly_id', POLY_ID))
                   : POLYS.filter(ee.Filter.eq('name', SITE_NAME));
print('Polygons used:', site.size());
var g = site.geometry(1);
var ring = g.buffer(RING_OUT, 1).difference(g.buffer(RING_IN, 1), 1);

// ---- 1. per-pass radar time series ----
var s1 = ee.ImageCollection('COPERNICUS/S1_GRD')
  .filterBounds(g).filterDate(START, END)
  .filter(ee.Filter.eq('instrumentMode', 'IW'))
  .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VV'))
  .select('VV');   // already in dB

var ts = s1.map(function (img) {
  var a = img.reduceRegion({reducer: ee.Reducer.mean(), geometry: g,    scale: 10, maxPixels: 1e8});
  var b = img.reduceRegion({reducer: ee.Reducer.mean(), geometry: ring, scale: 10, maxPixels: 1e8});
  return ee.Feature(null, {
    date: img.date().format('YYYY-MM-dd'), pass: img.get('orbitProperties_pass'),
    orbit: img.get('relativeOrbitNumber_start'), in_VV: a.get('VV'), ring_VV: b.get('VV')
  });
});
Export.table.toDrive({collection: ts, description: 's1_site_timeseries', fileFormat: 'CSV',
                      selectors: ['date', 'pass', 'orbit', 'in_VV', 'ring_VV']});

// ---- 2. picture: latest NAIP (Sentinel-2 outside the US) with inside + ring drawn on ----
var box = g.centroid(1).buffer(RING_OUT + 60, 1).bounds(1);
// Recent NAIP only, RGB only (old tiles have 3 bands, newer ones 4, and mosaic needs them to match)
var naip = ee.ImageCollection('USDA/NAIP/DOQQ').filterBounds(g).filterDate('2019-01-01', END)
  .sort('system:time_start').map(function (i) { return i.select(['R', 'G', 'B']); });
var s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED').filterBounds(g)
  .filterDate(ee.Date(END).advance(-1, 'year'), END)
  .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 20)).median();
var base = ee.Image(ee.Algorithms.If(naip.size().gt(0),
  naip.mosaic().visualize({min: 0, max: 255}),
  s2.visualize({bands: ['B4', 'B3', 'B2'], min: 0, max: 2500})));

var ringFill = ee.Image(1).clip(ring).visualize({palette: ['ffffff'], opacity: 0.30});
var ringEdge = ee.Image().byte().paint(ee.FeatureCollection([
    ee.Feature(g.buffer(RING_OUT, 1)), ee.Feature(g.buffer(RING_IN, 1))]), 1, 3)
  .visualize({palette: ['ffffff']});
var inside = ee.Image().byte().paint(ee.FeatureCollection([ee.Feature(g)]), 1, 4)
  .visualize({palette: ['ffd400']});
var pic = base.blend(ringFill).blend(ringEdge).blend(inside);

Export.image.toDrive({image: pic, description: 's1_site_picture', region: box, scale: 1,
                      crs: 'EPSG:3857', fileFormat: 'GeoTIFF', maxPixels: 1e9});

// ---- quick look ----
Map.centerObject(g, 16);
Map.addLayer(pic, {}, 'picture');
print(ui.Chart.feature.byFeature(ts.sort('date'), 'date', ['in_VV', 'ring_VV'])
  .setOptions({title: SITE_NAME + ': VV inside vs ring', pointSize: 2, lineWidth: 1}));
// Tasks tab -> RUN both exports.
