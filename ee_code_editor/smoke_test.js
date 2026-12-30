// Open Buildings 2.5D Temporal: smoke test. Paste into https://code.earthengine.google.com and Run.
// Checks: dataset id, bands, how years are encoded, native scale, and whether heights look right
// around HITEC City, Hyderabad (several 20-30 floor towers).
var LAT = 17.4435, LON = 78.3772, RADIUS_M = 600, YEAR = 2023, PRESENCE = 0.5;

var col = ee.ImageCollection('GOOGLE/Research/open-buildings-temporal/v1');
var pt = ee.Geometry.Point([LON, LAT]);
var here = col.filterBounds(pt);
print('images covering point (all years):', here.size());
var first = ee.Image(here.first());
print('bands:', first.bandNames());
print('properties:', first.propertyNames());
print('native scale (m) of building_height:', first.select('building_height').projection().nominalScale());
print('system:time_start values:', here.aggregate_array('system:time_start').map(function (t) { return ee.Date(t).format('YYYY-MM-dd'); }));
print('inference_time_epoch_s values:', here.aggregate_array('inference_time_epoch_s'));

var byDate = col.filterDate(YEAR + '-01-01', (YEAR + 1) + '-01-01');
var epoch = ee.Date(YEAR + '-06-30', 'America/Los_Angeles').millis().divide(1000);
var byEpoch = col.filter(ee.Filter.eq('inference_time_epoch_s', epoch));
print('images at point for YEAR via filterDate:', byDate.filterBounds(pt).size());
print('images at point for YEAR via epoch:', byEpoch.filterBounds(pt).size());

var img = byDate.mosaic();
var h = img.select('building_height').updateMask(img.select('building_presence').gte(PRESENCE));
var stats = h.reduceRegion({
  reducer: ee.Reducer.percentile([50, 90, 99]).combine(ee.Reducer.max(), '', true).combine(ee.Reducer.count(), '', true),
  geometry: pt.buffer(RADIUS_M), scale: 4, maxPixels: 1e9});
print('height stats (m) within radius:', stats);

// Exactly what the pipeline exports: uint16 decimetres, 0 = no building
var exportImg = h.multiply(10).round().clamp(0, 65535).toUint16().unmask(0).rename('height_dm');
print('export image:', exportImg);
Map.centerObject(pt, 16);
Map.setOptions('SATELLITE');
Map.addLayer(h, {min: 0, max: 60, palette: ['ffffcc', 'fd8d3c', 'bd0026', '49006a']}, 'building_height ' + YEAR);
