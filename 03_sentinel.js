// 03 — Sentinel-2 (optical) + Sentinel-1 (radar) time series: polygon vs surrounding ring.
// Hypotheses to test: gravel pad -> NDVI drops, SWIR/visible brightness rises;
// antennas + fencing -> VV/VH backscatter jumps. "in_" minus "ring_" isolates the local change
// from seasonal/regional change (crop cycles, drought, etc.).
// Note: S2 L2A is global only from ~Dec 2018 (Europe from 2017); S1 coverage is thinner
// 2022–2024 after the Sentinel-1B failure.

var POLYS = ee.FeatureCollection('projects/YOUR_PROJECT/assets/gateway_polygons');
var START = '2017-04-01', END = '2026-10-01';
var STEP_MONTHS = 3;                  // quarterly composites
var RING_IN = 50, RING_OUT = 300;     // metres

var csPlus = ee.ImageCollection('GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED');
var s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(POLYS.geometry())
  .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 70))
  .linkCollection(csPlus, ['cs_cdf'])
  .map(function (img) {
    return ee.Image(img.updateMask(img.select('cs_cdf').gte(0.6))
      .select(['B2', 'B3', 'B4', 'B8', 'B11', 'B12']).divide(10000)
      .copyProperties(img, ['system:time_start']));
  });

var s1 = ee.ImageCollection('COPERNICUS/S1_GRD')
  .filterBounds(POLYS.geometry())
  .filter(ee.Filter.eq('instrumentMode', 'IW'))
  .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VV'))
  .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VH'))
  .select(['VV', 'VH']);   // already in dB

function composite(start) {
  var end = start.advance(STEP_MONTHS, 'month');
  var o = s2.filterDate(start, end).median();
  return o.addBands([
    o.normalizedDifference(['B8', 'B4']).rename('NDVI'),
    o.normalizedDifference(['B11', 'B8']).rename('NDBI'),
    o.select(['B2', 'B3', 'B4']).reduce(ee.Reducer.mean()).rename('VIS_BRIGHT')
  ]).addBands(s1.filterDate(start, end).median());
}

var nSteps = ee.Date(END).difference(ee.Date(START), 'month').divide(STEP_MONTHS).floor();
var starts = ee.List.sequence(0, nSteps.subtract(1)).map(function (i) {
  return ee.Date(START).advance(ee.Number(i).multiply(STEP_MONTHS), 'month');
});

// reduceRegion's mean is area-weighted, so even sub-pixel polygons get a value.
function buildTable(polys) {
  return ee.FeatureCollection(starts.map(function (d) {
    d = ee.Date(d);
    var C = composite(d);
    var Cin = C.regexpRename('^', 'in_'), Crg = C.regexpRename('^', 'ring_');
    return polys.map(function (f) {
      var g = f.geometry();
      var ring = g.buffer(RING_OUT).difference(g.buffer(RING_IN));
      var a = Cin.reduceRegion({reducer: ee.Reducer.mean(), geometry: g,    scale: 10, maxPixels: 1e8});
      var b = Crg.reduceRegion({reducer: ee.Reducer.mean(), geometry: ring, scale: 10, maxPixels: 1e8});
      return ee.Feature(null, a.combine(b)).set({
        poly_id: f.get('poly_id'), site_uid: f.get('site_uid'), name: f.get('name'),
        in_naip: f.get('in_naip'), naip_date: f.get('naip_date'),
        period_start: d.format('YYYY-MM-dd'), 'system:time_start': d.millis()
      });
    });
  })).flatten();
}

// Full long-format table (poly × quarter) for analysis in pandas: contrast = in_X - ring_X,
// then look for the first sustained step change per polygon.
Export.table.toDrive({collection: buildTable(POLYS), description: 'sentinel_in_vs_ring_quarterly',
                      fileFormat: 'CSV'});

// ---- Quick look at one site ----
var SITE_NAME = 'Blountsville, AL';
var one = buildTable(POLYS.filter(ee.Filter.eq('name', SITE_NAME)));
[['in_NDVI', 'ring_NDVI'], ['in_VIS_BRIGHT', 'ring_VIS_BRIGHT'], ['in_VV', 'ring_VV'], ['in_VH', 'ring_VH']]
  .forEach(function (pair) {
    print(ui.Chart.feature.byFeature(one, 'system:time_start', pair)
      .setOptions({title: SITE_NAME + ': ' + pair[0] + ' vs ' + pair[1], pointSize: 3, lineWidth: 1}));
  });

var site = POLYS.filter(ee.Filter.eq('name', SITE_NAME));
Map.centerObject(site, 17);
Map.addLayer(composite(ee.Date('2019-04-01')), {bands: ['B4', 'B3', 'B2'], max: 0.25}, 'S2 2019 Q2', false);
Map.addLayer(composite(ee.Date('2025-04-01')), {bands: ['B4', 'B3', 'B2'], max: 0.25}, 'S2 2025 Q2');
Map.addLayer(composite(ee.Date('2025-04-01')), {bands: ['VV'], min: -20, max: 5}, 'S1 VV 2025 Q2', false);
Map.addLayer(ee.Image().paint(site, 0, 2), {palette: ['yellow']}, 'polygons');
