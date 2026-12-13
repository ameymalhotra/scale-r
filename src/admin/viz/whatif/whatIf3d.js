// 3D buildings on the What-If map (D-235). Display only: the extruded shapes come from the Mapbox basemap's own
// building layer and are not linked to the model's buildings (the damage dots), so nothing here changes a number.
// Why Mapbox and not the county footprint tiles (public/layers/buildings): only 4.6% of those footprints carry a
// height (41,727 of 902,498 tile features; Brickell 5 of 1,164, Miami Beach 0 of 590), so almost every building
// would be the same one-storey box (methodology note M18).

export const LAYER_3D = 'wi-buildings-3d';
export const ZOOM_3D = 14;          // shapes from zoom 14, like the county footprint toggle on the dashboard
export const PITCH_3D = 55;         // tilt when 3D is switched on; flat (0) when off
export const DEFAULT_HEIGHT_M = 3;  // one storey, for a building the basemap gives no height
export const BELOW = ['wi-dry', 'wi-buildings'];  // the extrusions go under the model's first point layer
export const HINT_3D = 'Zoom in to see 3D buildings';

const STREETS = 'mapbox.mapbox-streets-v8';

/** Id of the basemap's vector source that holds Mapbox Streets v8 (the "building" source layer), or null. */
export function streetsSourceId(style) {
  const sources = style?.sources || {};
  for (const [id, s] of Object.entries(sources)) {
    if (s?.type === 'vector' && String(s.url || '').split(/[,/]/).includes(STREETS)) return id;
  }
  return null;
}

/** A Mapbox expression for a numeric property in metres, or `fallback` when the property is missing or not above 0. */
export function metres(prop, fallback) {
  const v = ['to-number', ['get', prop], 0];
  return ['case', ['all', ['has', prop], ['>', v, 0]], v, fallback];
}

/** Neutral grey that reads on both the light map and the satellite imagery; see-through so streets show between. */
export function paint3d(satellite) {
  return {
    'fill-extrusion-color': satellite ? '#e4e7eb' : '#e6e9ed',   // light, so the grey "floods today" dots stand out
    'fill-extrusion-opacity': satellite ? 0.7 : 0.55,
    'fill-extrusion-height': metres('height', DEFAULT_HEIGHT_M),
    'fill-extrusion-base': metres('min_height', 0),
  };
}

/** Outline of the model's building dots. Off: exactly what the satellite switch sets (D-226). On: a 1 px outline, dark on
 *  the light map and white on imagery, because the grey dots otherwise blend into grey buildings when tilted. */
export function dotStroke(on, satellite) {
  if (!on) return { width: satellite ? 0.6 : 0, color: '#ffffff' };
  return { width: 1, color: satellite ? '#ffffff' : '#4b5563' };
}

/** The fill-extrusion layer: only shapes Mapbox marks for extrusion, nothing underground. */
export function layer3d(sourceId, satellite) {
  return {
    id: LAYER_3D,
    type: 'fill-extrusion',
    source: sourceId,
    'source-layer': 'building',
    minzoom: ZOOM_3D,
    filter: ['all', ['==', ['get', 'extrude'], 'true'], ['!=', ['get', 'underground'], 'true']],
    layout: { visibility: 'visible' },
    paint: paint3d(satellite),
  };
}

/** The first model layer that exists, so the extrusions sit under every dot, marker, wall, area and draft. */
export function beforeLayer(hasLayer) {
  return BELOW.find((id) => hasLayer(id));
}

/** Camera change for the switch: tilt on; flat and north up off. */
export function view3d(on) {
  return on ? { pitch: PITCH_3D } : { pitch: 0, bearing: 0 };
}

/** Button text, label and hint for the switch. */
export function button3d(on, zoom) {
  const label = on ? 'Hide 3D buildings' : 'Show 3D buildings';
  const hint = on && zoom < ZOOM_3D;
  return { label, title: hint ? HINT_3D : label, pressed: String(on), hint };
}
