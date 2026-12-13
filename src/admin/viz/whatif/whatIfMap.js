import mapboxgl from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';
import {
  SETTINGS, benefitPerDollar, buildingId, elevate, explainBuilding, groundAboveTop, makeContext, picksForIds, pointLineDist, seawallReasons,
  seawallTileKeys, snapToShore, tilesForBox, toUtm17, topHomes, wallBetween, wallGround,
} from './whatIfEngine.js';
import { REASON_STYLE, RESIDENTS_TOOLTIP, buildingType, cardHtml, dryHtml, facts, groundChip, heightHtml, measuringPointText, moneyShort, nearestWater, noGround, reasonSentence, residentFlag, shortSentence } from './whatIfExplain.js';
import { loadJson, tileStore } from './whatIfData.js';
import { markerList, projectsAfterExamples, setAside, tabChange } from './whatIfTabs.js';
import { createTour } from './whatIfTour.js';
import { DRY_COLOR, DRY_LABEL, DRY_LINE, FEW_COLOR, GRID_LEGEND, RAIN_NOTE, cellHtml, gridClasses, gridColor, gridGeo, hoverLine } from './whatIfGrid.js';

mapboxgl.accessToken = import.meta.env.VITE_MAPBOX_ACCESS_TOKEN;

// Admin only (D-095, D-200). Engine: whatIfEngine.js, a copy of Modules B and C checked against Python
// (whatIfParity.test.js). Data: "Modelling Data from Web/scripts/benefit/export_what_if.py" (D-199).
// Layout (D-208): map first, a small toolbar, one result card; reasons and other layers behind "Show why".
import { LAYER_3D, beforeLayer, button3d, dotStroke, layer3d, paint3d, streetsSourceId, view3d } from './whatIf3d.js';

const FT = 0.3048;
const SHORT_WALL_FT = 200;
const MAX_SHORE_M = 500;
const BUILDING_ZOOM = 13;   // buildings fully shown; the 1 km summary grid is gone (D-229)
const FADE_ZOOM = 12.5;     // from here the grid fades out and the buildings fade in; 12.5 not 12 cuts the worst first download from 14.0 to 10.7 MB (D-229)
const MAX_VIEW_TILES = 120; // worst case at zoom 12.5 on a 1920 x 1080 screen: 101 tiles with buildings, 10.7 MB (D-229)
const DAMAGE_STOPS = [[0, '#d9dde1'], [100, '#fdd49e'], [1000, '#fc8d59'], [10000, '#d7301f'], [50000, '#7f0000']];
const STILL_FLOODS = '#a3acb4';
const LOW_STRETCH = '#b9b1a3';   // muted: stretches of a wall where the ground is already at or above its top (D-232)
const PROTECTED = '#1a7f4b';
const EMPTY = { type: 'FeatureCollection', features: [] };
// the 1 km grid fades out from FADE_ZOOM to BUILDING_ZOOM (D-229); peak opacity v (lower on satellite imagery, D-226)
const gridFade = (v) => ['interpolate', ['linear'], ['zoom'], FADE_ZOOM, v, BUILDING_ZOOM, 0];
const GRID_OPACITY = { map: 0.7, satellite: 0.6 };
// buildings fade in over the same zooms (D-229)
const fadeIn = (v) => ['interpolate', ['linear'], ['zoom'], FADE_ZOOM, 0, BUILDING_ZOOM, v];
const HINT_KEY = 'whatif-hint-done';

const fmt = (n) => (n == null || Number.isNaN(n) ? 'n/a' : Math.round(n).toLocaleString('en-US'));
const money = moneyShort;
const ratio = (v) => (Number.isFinite(v) ? `$${v.toFixed(2)}` : 'n/a');
const plural = (n, one, many) => `${fmt(n)} ${Math.round(n) === 1 ? one : many}`;
const esc = (t) => String(t).replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]));
function storageGet(k) { try { return window.localStorage.getItem(k); } catch { return null; } }
function storageSet(k, v) { try { window.localStorage.setItem(k, v); } catch { /* private window: the hint shows again next time */ } }

function aboutHtml() {
  return `
    <div class="about-head"><h2>About this tool</h2><button type="button" class="btn small" id="about-close">Close</button></div>
    <ul class="about-list">
      <li><b>What it does:</b> place a seawall or raise homes, and see how much flood damage it prevents each year and whether that pays back its cost.</li>
      <li><b>Data:</b> buildings from the national building inventory; storm water levels from FEMA's 2027 Miami-Dade flood study; costs from public seawall projects in Miami-Dade and Broward and FEMA home-raising grants.</li>
      <li><b>How projects work:</b> a seawall keeps sea water out up to its top (in feet NAVD88, the same along the whole wall; the card says how tall that is above the ground, from USGS lidar), for buildings behind it whose nearest water is that shore, within 1 km. Raising a home lifts its first floor.</li>
      <li><b>Benefit per dollar:</b> damage prevented over the project's life (50 years for a wall, 30 for a home), discounted at 7% a year as FEMA does, divided by the cost. Above $1, it pays back.</li>
      <li><b>Main limits:</b> rainfall flooding is modelled only in two basins (C-8 and C-9); floor heights are mostly estimated; high-tide (king tide) flooding is not included.</li>
    </ul>
    <details class="more"><summary>More detail</summary>
      <p>Damage curves from the US Army Corps of Engineers turn water depth above the first floor into dollars. The five storms (10, 25, 50, 100 and 500-year) are combined into a yearly average. A seawall counts only for buildings whose straight line to the shore crosses the wall, whose ground is below the wall top, whose nearest open water is that shore rather than a canal, creek or inner waterway (FEMA 2027 water lines), and that are within 1 km of the wall. Water flowing around the ends over open ground is not modelled, so short walls can look better than they are. Seawall upkeep: 1% of the cost a year (assumed). FEMA has used 7% since 2025; the 3.1% rate FEMA used in 2023 and 2024 is shown as a sensitivity (FEMA BCA Toolkit help content, 28 August 2025, page 59). No sea level rise. Damage counts buildings only, not roads or utilities. Property value changes are shown separately and kept out of benefit per dollar. The browser engine matches the Python model to within 0.001% on every Part 2 test project. Heights are in feet above NAVD88, the standard US land datum.</p>
      <p>3D buildings (the 3D button, from zoom 14): building shapes and heights from the Mapbox basemap (Mapbox Streets, mostly OpenStreetMap), in metres; a building with no height is drawn one storey (3 m) tall. They are for orientation only: they are not the model's buildings, are not coloured by damage, and change no number. The model's buildings stay the dots on top.</p>
      <p>Reports: "Modelling Data from Web/reports/benefit/typical_projects_part2.md" and "admin_what_if_part2.md".</p>
    </details>
    <p class="about-foot">Estimates for discussion, not for decisions. Other views: <a href="/admin/viz">Resilience gap map</a> · <a href="/admin/viz/scenario">Scenarios</a></p>`;
}

/** Builds the view into the markup already on the page; returns a cleanup function. */
export function mount() {
  let removed = false;
  const $ = (id) => document.getElementById(id);
  const root = document.querySelector('.viz-whatif');
  const mobile = () => window.innerWidth <= 768;
  const sidePad = () => {
    if (!mobile()) return { left: 390, right: 90, top: 60, bottom: 200 };   // room for the side column and the legend
    const h = $('side')?.getBoundingClientRect().height || 120;
    return { top: Math.min(h, window.innerHeight * 0.5) + 30, left: 40, right: 40, bottom: 170 };
  };
  const map = new mapboxgl.Map({
    container: 'map',
    style: 'mapbox://styles/mapbox/light-v11',
    center: [-80.3, 25.72],
    zoom: 9.6,
    padding: mobile() ? { top: 110 } : { left: 380 },
    doubleClickZoom: true,
  });
  // the compass shows only while 3D buildings are on (CSS, .wi-3d-on), so users can turn the map back to north (D-235)
  map.addControl(new mapboxgl.NavigationControl({ showCompass: true, visualizePitch: true }), 'top-right');
  // satellite view, same button as the public dashboard (D-226); a raster layer under the tool's layers, so
  // switching keeps every project and layer (the dashboard swaps the whole style instead)
  let satellite = false;
  let satButton = null;
  // 3D buildings (D-235): off by default; with it off nothing is added to the map
  let buildings3d = false;
  let button3dEl = null;
  let hint3dEl = null;
  const renderSatButton = () => {
    if (!satButton) return;
    const label = satellite ? 'Switch map to standard view' : 'Switch map to satellite view';
    satButton.textContent = satellite ? '🗺️' : '🛰️';
    satButton.title = label;
    satButton.setAttribute('aria-label', label);
    satButton.setAttribute('aria-pressed', String(satellite));
  };
  map.addControl({
    onAdd() {
      const box = document.createElement('div');
      box.className = 'mapboxgl-ctrl mapboxgl-ctrl-group wi-sat-ctrl';   // on phones moved to the bottom left (whatIfMap.css)
      satButton = document.createElement('button');
      satButton.type = 'button';
      satButton.className = 'map-style-toggle-ctrl';
      satButton.addEventListener('click', () => { satellite = !satellite; renderSatButton(); applySatellite(); apply3d(); });
      renderSatButton();
      box.appendChild(satButton);
      // 3D buildings (D-235), same group so it follows the satellite button on phones
      const wrap = document.createElement('div');
      wrap.className = 'wi-3d-wrap';
      button3dEl = document.createElement('button');
      button3dEl.type = 'button';
      button3dEl.className = 'map-style-toggle-ctrl wi-3d-btn';
      button3dEl.textContent = '3D';
      button3dEl.addEventListener('click', () => { buildings3d = !buildings3d; render3dButton(); apply3d(); map.easeTo({ ...view3d(buildings3d), duration: 700 }); });
      hint3dEl = document.createElement('span');
      hint3dEl.className = 'wi-3d-hint';
      hint3dEl.textContent = button3d(true, 0).title;
      hint3dEl.hidden = true;
      wrap.append(button3dEl, hint3dEl);
      render3dButton();
      box.appendChild(wrap);
      this.box = box;
      return box;
    },
    onRemove() { this.box?.remove(); satButton = null; button3dEl = null; hint3dEl = null; },
  }, 'top-right');
  function render3dButton() {
    if (!button3dEl) return;
    const b = button3d(buildings3d, map.getZoom());
    button3dEl.title = b.title;
    button3dEl.setAttribute('aria-label', b.label);
    button3dEl.setAttribute('aria-pressed', b.pressed);
    button3dEl.classList.toggle('is-active', buildings3d);
    hint3dEl.hidden = !b.hint;
    root?.classList.toggle('wi-3d-on', buildings3d);
  }
  map.on('zoomend', render3dButton);
  function apply3d() {
    if (!mapReady) return;   // applied once the layers exist (end of the load handler)
    if (!map.getLayer(LAYER_3D)) {
      if (!buildings3d) return;
      const src = streetsSourceId(map.getStyle());
      if (!src) return;
      map.addLayer(layer3d(src, satellite), beforeLayer((id) => Boolean(map.getLayer(id))));
    }
    for (const [k, v] of Object.entries(paint3d(satellite))) map.setPaintProperty(LAYER_3D, k, v);
    map.setLayoutProperty(LAYER_3D, 'visibility', buildings3d ? 'visible' : 'none');
    const st = dotStroke(buildings3d, satellite);   // only once 3D has been used; off it restores the satellite values
    map.setPaintProperty('wi-buildings', 'circle-stroke-width', st.width);
    map.setPaintProperty('wi-buildings', 'circle-stroke-color', st.color);
  }
  function applySatellite() {
    if (!mapReady) return;   // applied once the layers exist (end of the load handler)
    map.setLayoutProperty('wi-satellite', 'visibility', satellite ? 'visible' : 'none');
    // keep the tool's own marks readable on imagery
    map.setPaintProperty('wi-buildings', 'circle-stroke-width', satellite ? 0.6 : 0);
    map.setPaintProperty('wi-buildings', 'circle-stroke-color', '#ffffff');
    map.setPaintProperty('wi-shore', 'line-color', satellite ? '#5fb4ff' : '#2f6db5');
    map.setPaintProperty('wi-basins-line', 'line-color', satellite ? '#9cc3ff' : '#3b6fb6');
    map.setPaintProperty('wi-grid', 'fill-opacity', gridFade(satellite ? GRID_OPACITY.satellite : GRID_OPACITY.map));
  }

  let man = null; let ctx = null; let store = null; let dryStore = null; let shoreUtm = []; let shoreLL = []; let examples = []; let shoreGround = null; let grid = null; let ngInView = false; let gridPopup = null;
  let tool = null;
  let ownProjects = null; // the user's own projects, set aside while the Examples tab is open (D-213)
  let damageExpr = STILL_FLOODS;
  let emode = 'area';
  let why = false;
  let showPoints = false;  // measuring points along the shoreline (D-227), off by default
  let showLinks = true;   // lines to nearest water on by default once Show why is on; drawn only for buildings behind the wall (D-217, D-220)
  const BEHIND_WALL = new Set(['protected', 'overtopped']);
  let drawing = null;           // {kind: 'wall' | 'area' | 'click', pts: [[lon, lat], ...]}
  const projects = [];
  let sel = -1;
  let counter = 0;
  let mapReady = false;
  let editingCost = false;
  const tileFeatures = new Map();
  const dryFeatures = new Map();
  const dragTimes = [];
  const popup = new mapboxgl.Popup({ closeButton: false, closeOnClick: false, className: 'tip', offset: 8 });
  const infoPopup = new mapboxgl.Popup({ closeButton: true, closeOnClick: true, className: 'tip', offset: 10, maxWidth: '260px' });
  // building card, anchored to the building (D-211); mapbox picks the side with room
  const cardPopup = new mapboxgl.Popup({ closeButton: true, closeOnClick: false, className: 'cardpop', offset: 12, maxWidth: '340px', focusAfterOpen: false });


  $('about').innerHTML = aboutHtml();
  const status = (t) => { $('status').textContent = t || ''; };
  if (storageGet(HINT_KEY) !== '1') $('hint').hidden = false;
  function hideHint() { $('hint').hidden = true; storageSet(HINT_KEY, '1'); }

  // ---------------------------------------------------------------- data
  const ready = (async () => {
    status('Loading the flood data…');
    const [m, curves, shore, ex, sg, gr] = await Promise.all([
      loadJson('manifest.json'), loadJson('curves.json'), loadJson('shoreline.geojson'),
      loadJson('examples.json').catch(() => []), loadJson('shore_ground.json'), loadJson('grid.json').catch(() => null),
    ]);
    grid = gr;
    man = m; shoreGround = sg; ctx = makeContext(m, curves); store = tileStore(m); dryStore = tileStore(m, undefined, m.dry_tiles); examples = ex;
    shoreLL = shore.features.flatMap((f) => (f.geometry.type === 'LineString' ? [f.geometry.coordinates] : f.geometry.coordinates));
    shoreUtm = shoreLL.map((line) => line.map(([lo, la]) => toUtm17(lo, la)));
    status('');
    return { shore };
  })();
  ready.catch((e) => {
    if (!removed) { $('results').hidden = false; $('results').innerHTML = `<p class="warn">The flood data could not be loaded (${esc(e.message)}). Sign in again, or ask an admin.</p>`; }
    status('');
  });

  // ---------------------------------------------------------------- map layers
  map.on('load', async () => {
    let geo;
    try { geo = await ready; } catch { return; }
    if (removed) return;
    const basins = await loadJson('rain_basins.geojson').catch(() => EMPTY);
    map.addSource('wi-grid', { type: 'geojson', data: grid ? gridGeo(grid) : EMPTY });
    map.addSource('wi-buildings', { type: 'geojson', data: EMPTY });
    map.addSource('wi-dry', { type: 'geojson', data: EMPTY });
    map.addSource('wi-shore', { type: 'geojson', data: geo.shore });
    // measuring points (D-227): ground read from USGS lidar every 20 m along the shoreline, off by default
    map.addSource('wi-mpoints', { type: 'geojson', data: { type: 'FeatureCollection', features: shoreGround.lon.map((lo, i) => (
      { type: 'Feature', properties: { g: shoreGround.ground[i] ?? -999, skipped: shoreGround.ground[i] == null }, geometry: { type: 'Point', coordinates: [lo, shoreGround.lat[i]] } })) } });
    map.addSource('wi-basins', { type: 'geojson', data: basins });
    // one label per basin, at the middle of its largest part (polygon labels would repeat on every map tile)
    const labelPts = new Map();
    for (const f of basins.features) {
      const ring = f.geometry.type === 'Polygon' ? f.geometry.coordinates[0] : f.geometry.coordinates[0][0];
      const xs = ring.map((q) => q[0]); const ys = ring.map((q) => q[1]);
      const area = (Math.max(...xs) - Math.min(...xs)) * (Math.max(...ys) - Math.min(...ys));
      const name = f.properties.basin;
      if (!labelPts.has(name) || labelPts.get(name).area < area) {
        labelPts.set(name, { area, at: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2] });
      }
    }
    map.addSource('wi-basin-labels', { type: 'geojson', data: { type: 'FeatureCollection', features: [...labelPts].map(([basin, v]) => (
      { type: 'Feature', properties: { basin }, geometry: { type: 'Point', coordinates: v.at } })) } });
    for (const s of ['wi-areas', 'wi-walls', 'wi-wall-low', 'wi-ends', 'wi-hit', 'wi-draft', 'wi-reason', 'wi-links']) map.addSource(s, { type: 'geojson', data: EMPTY });
    // satellite imagery (hidden until switched on); below every tool layer and above the light basemap and its labels
    map.addSource('wi-satellite', { type: 'raster', url: 'mapbox://mapbox.satellite', tileSize: 256 });
    map.addLayer({ id: 'wi-satellite', type: 'raster', source: 'wi-satellite', layout: { visibility: 'none' } });
    const damageColor = (prop) => ['step', ['get', prop], ...DAMAGE_STOPS.flatMap(([v, c], k) => (k === 0 ? [c] : [v, c]))];
    // county summary grid (D-229): 1 km squares coloured by yearly damage, fading out as the buildings fade in
    map.addLayer({ id: 'wi-grid', type: 'fill', source: 'wi-grid', maxzoom: BUILDING_ZOOM,
      paint: { 'fill-color': grid ? gridColor(grid.breaks.rounded) : FEW_COLOR, 'fill-opacity': gridFade(GRID_OPACITY.map) } });
    map.addLayer({ id: 'wi-grid-line', type: 'line', source: 'wi-grid', maxzoom: BUILDING_ZOOM,
      paint: { 'line-color': '#ffffff', 'line-width': ['interpolate', ['linear'], ['zoom'], 9, 0.2, 12, 0.8], 'line-opacity': gridFade(0.8) } });
    // squares with buildings but no flooding: outlined so they read as "nothing here", not as a light damage class (D-231)
    map.addLayer({ id: 'wi-grid-dry', type: 'line', source: 'wi-grid', maxzoom: BUILDING_ZOOM, filter: ['==', ['get', 'dry'], 1],
      paint: { 'line-color': DRY_LINE, 'line-width': ['interpolate', ['linear'], ['zoom'], 9, 0.6, 12, 1.2], 'line-opacity': gridFade(1) } });
    map.addLayer({ id: 'wi-basins-fill', type: 'fill', source: 'wi-basins', paint: { 'fill-color': '#3b6fb6', 'fill-opacity': 0.04 } });
    map.addLayer({ id: 'wi-basins-line', type: 'line', source: 'wi-basins', paint: { 'line-color': '#3b6fb6', 'line-width': 1.6, 'line-dasharray': [3, 2] } });
    map.addLayer({ id: 'wi-basins-label', type: 'symbol', source: 'wi-basin-labels',
      layout: { 'text-field': ['concat', ['get', 'basin'], ' basin:\nrain flooding modelled'], 'text-size': 11, 'text-allow-overlap': false },
      paint: { 'text-color': '#2a5592', 'text-halo-color': '#fff', 'text-halo-width': 1.4 } });
    map.addLayer({ id: 'wi-shore', type: 'line', source: 'wi-shore', minzoom: 10, paint: { 'line-color': '#2f6db5', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 1, 15, 2.5], 'line-opacity': 0.85 } });
    map.addLayer({ id: 'wi-mpoints', type: 'circle', source: 'wi-mpoints', minzoom: 12, layout: { visibility: 'none' },
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 2, 16, 4.5], 'circle-stroke-color': '#fff', 'circle-stroke-width': 0.8,
        'circle-color': ['case', ['get', 'skipped'], '#9aa3ab', ['interpolate', ['linear'], ['get', 'g'], -2, '#2c7bb6', 0, '#abd9e9', 2, '#ffffbf', 4, '#fdae61', 7, '#d7191c']] } });
    // buildings the model expects water never to reach: faint hollow dots, shown by default so areas with no flooding
    // do not look empty (D-231; under "Show why" only before)
    map.addLayer({ id: 'wi-dry', type: 'circle', source: 'wi-dry', minzoom: FADE_ZOOM,
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 13, 1.4, 16, 3, 18, 5.5], 'circle-color': ['case', ['==', ['get', 'ng'], 1], '#efe7d6', '#ffffff'],
        'circle-stroke-color': ['case', ['==', ['get', 'ng'], 1], '#8a6d3b', '#b3bcc4'],   // no ground height: not modelled (D-233)
        'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 13, 0.6, 16, 1.2], 'circle-opacity': fadeIn(0.9), 'circle-stroke-opacity': fadeIn(1) } });
    map.addLayer({ id: 'wi-buildings', type: 'circle', source: 'wi-buildings', minzoom: FADE_ZOOM,
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 13, 1.8, 16, 4, 18, 7], 'circle-color': STILL_FLOODS,
        'circle-stroke-width': 0, 'circle-opacity': fadeIn(0.85), 'circle-stroke-opacity': fadeIn(1) } });

    damageExpr = damageColor('eyd');
    // explanation layer (D-204): each flooding building near the selected wall coloured by its reason, and an optional
    // line to nearest water (a straight line to its closest open water, not the path water takes, D-220); under "Show why" (D-208)
    const reasonColor = ['match', ['get', 'r'], ...Object.entries(REASON_STYLE).flatMap(([k, v]) => [k, v.color]), '#999'];
    map.addLayer({ id: 'wi-links', type: 'line', source: 'wi-links', paint: { 'line-color': reasonColor, 'line-width': 0.9, 'line-opacity': 0.75 } });
    map.addLayer({ id: 'wi-reason', type: 'circle', source: 'wi-reason',
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 12, 2.5, 16, 5.5, 18, 8], 'circle-color': reasonColor,
        'circle-stroke-color': '#fff', 'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 12, 0.3, 16, 1] } });
    map.addLayer({ id: 'wi-areas-fill', type: 'fill', source: 'wi-areas', paint: { 'fill-color': ['case', ['get', 'sel'], '#f47321', '#01321e'], 'fill-opacity': 0.12 } });
    map.addLayer({ id: 'wi-areas-line', type: 'line', source: 'wi-areas', paint: { 'line-color': ['case', ['get', 'sel'], '#f47321', '#01321e'], 'line-width': 2 } });
    // protected buildings (green) and raised homes (green with a ring), at every zoom
    map.addLayer({ id: 'wi-hit-halo', type: 'circle', source: 'wi-hit', filter: ['==', ['get', 't'], 'raised'],
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 7, 16, 12, 18, 16], 'circle-color': PROTECTED, 'circle-opacity': 0.15,
        'circle-stroke-color': PROTECTED, 'circle-stroke-width': 1.5 } });
    map.addLayer({ id: 'wi-hit', type: 'circle', source: 'wi-hit',
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 3, 16, 5.5, 18, 9],
        'circle-color': PROTECTED, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.2 } });
    map.addLayer({ id: 'wi-walls-ghost', type: 'line', source: 'wi-walls', filter: ['==', ['get', 'ghost'], true],
      paint: { 'line-color': '#f47321', 'line-width': 2, 'line-opacity': 0.6, 'line-dasharray': [2, 2] } });
    map.addLayer({ id: 'wi-walls-case', type: 'line', source: 'wi-walls', filter: ['!=', ['get', 'ghost'], true], layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: { 'line-color': '#fff', 'line-width': ['case', ['get', 'sel'], 11, 8] } });
    map.addLayer({ id: 'wi-walls', type: 'line', source: 'wi-walls', filter: ['!=', ['get', 'ghost'], true], layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: { 'line-color': ['case', ['get', 'sel'], '#f47321', '#01321e'], 'line-width': ['case', ['get', 'sel'], 7, 5] } });
    // stretches where the ground is as high as the top or higher: muted over the wall (D-232)
    map.addLayer({ id: 'wi-wall-low', type: 'line', source: 'wi-wall-low', layout: { 'line-cap': 'butt', 'line-join': 'round' },
      paint: { 'line-color': LOW_STRETCH, 'line-width': 7 } });
    // the selected wall's two ends: drag one to move it; the wall is placed again along the shoreline on drop (D-232)
    map.addLayer({ id: 'wi-ends', type: 'circle', source: 'wi-ends',
      paint: { 'circle-radius': 7, 'circle-color': '#ffffff', 'circle-stroke-color': '#f47321', 'circle-stroke-width': 3 } });
    // the numbered project markers are page elements, not map layers (D-214): see drawMarkers
    map.addLayer({ id: 'wi-draft-line', type: 'line', source: 'wi-draft', paint: { 'line-color': '#f47321', 'line-width': 3, 'line-dasharray': [2, 1] } });
    map.addLayer({ id: 'wi-draft-pts', type: 'circle', source: 'wi-draft', filter: ['==', ['geometry-type'], 'Point'],
      paint: { 'circle-radius': 4, 'circle-color': '#f47321', 'circle-stroke-color': '#fff', 'circle-stroke-width': 1 } });
    mapReady = true;
    applySatellite();
    apply3d();
    applyLayers();
    refreshBuildings();
    drawProjects();
  });

  /** The tooltip under the input ends with the height above the ground for the selected wall (M12 §7a). */
  function crestTip(p) {
    const base = "Heights are measured from NAVD88, the same reference as FEMA's flood levels. The same top is used along the whole wall.";
    const g = p?.ground;
    const here = g && g.how !== 'none'
      ? ` About ${Math.abs(g.heightMedian).toFixed(1)} ft ${g.heightMedian >= 0 ? 'above' : 'below'} the ground here.` : '';
    $('crest-tip').dataset.tip = base + here;
  }

  /** What the map shows: simple by default, everything else under "Show why" (D-208). */
  function applyLayers() {
    if (!mapReady) return;
    const vis = (id, on) => map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
    for (const id of ['wi-basins-fill', 'wi-basins-line', 'wi-basins-label', 'wi-reason']) vis(id, why);
    vis('wi-links', why && showLinks);
    vis('wi-shore', why || tool === 'seawall' || drawing?.kind === 'wall');
    vis('wi-mpoints', showPoints);
    map.setPaintProperty('wi-buildings', 'circle-color', why ? damageExpr : STILL_FLOODS);
    renderLegend();
  }

  function renderLegend() {
    const p = projects[sel];
    const hasWall = projects.some((q) => q.kind === 'seawall');
    const items = [];
    const dot = (c, t, extra = '') => `<div><span class="sw" style="background:${c};${extra}"></span>${t}</div>`;
    if (!why) {
      if (projects.length) items.push(dot(PROTECTED, 'Protected'));
      items.push(dot(STILL_FLOODS, projects.length ? 'Still floods' : 'Floods in a storm today'));
      items.push(dot('#fff', 'Stays dry in every modelled storm', 'border:1px solid #b3bcc4'));
      if (ngInView && map.getZoom() >= FADE_ZOOM) items.push(dot('#efe7d6', 'Not modelled: no ground height', 'border:1px solid #8a6d3b'));   // D-233
      if (projects.some((q) => q.kind === 'elevation')) items.push(dot(PROTECTED, 'Raised home', 'box-shadow:0 0 0 3px rgba(26,127,75,0.25)'));
    } else {
      items.push(`<div class="ramp"><span>Yearly damage</span>${DAMAGE_STOPS.slice(1).map(([, c]) => `<i style="background:${c}"></i>`).join('')}<span>$100 to $50k+</span></div>`);
      items.push(dot('#fff', 'Stays dry in every modelled storm', 'border:1px solid #b3bcc4'));
      if (ngInView && map.getZoom() >= FADE_ZOOM) items.push(dot('#efe7d6', 'Not modelled: no ground height', 'border:1px solid #8a6d3b'));   // D-233
      if (p?.kind === 'seawall' && p.reasonCounts) {
        items.push(`<label class="switch sub"><input type="checkbox" id="links" ${showLinks ? 'checked' : ''}><span>Show each building's nearest water</span><button type="button" class="q" data-tip="Straight line to the closest open water (bay, canal or creek). Used to decide whether the wall is between the building and the water. It is not the path water would take.">?</button></label>`);
        items.push(`<div class="lg-h">Within 1 km of ${esc(p.name)}</div>`);
        for (const [k, v] of Object.entries(REASON_STYLE)) {
          if (p.reasonCounts[k]) items.push(`<div title="${esc(v.label)}"><span class="sw" style="background:${v.color}"></span>${v.short} <b>${fmt(p.reasonCounts[k])}</b></div>`);
        }
      }
      items.push('<div><span class="ln"></span>Rain flooding modelled (C-8, C-9)</div>');
    }
    if (hasWall) items.push('<div><span class="ln" style="border-top:3px solid #f47321"></span>Wall</div>');
    if (why || tool === 'seawall' || drawing?.kind === 'wall') items.push('<div><span class="ln" style="border-top:2.5px solid #2f6db5"></span>Coast: walls go here</div>');
    if (map.getZoom() < BUILDING_ZOOM) items.push('<div class="muted">Zoom in to see buildings</div>');
    items.push(`<div class="rain-note">${RAIN_NOTE}</div>`);   // D-231
    $('legend').innerHTML = `<label class="switch"><input type="checkbox" id="why" ${why ? 'checked' : ''}><span>Show why</span></label>${gridLegend()}<div class="items">${items.join('')}</div>`;
  }
  /** The 1 km squares' key, while they are on screen (D-229). */
  function gridLegend() {
    if (!grid || map.getZoom() >= BUILDING_ZOOM) return '';
    const rows = gridClasses(grid.breaks.rounded).map((c) => `<span><i style="background:${c.color}"></i>${c.label}</span>`).join('');
    return `<div class="glegend"><p>${GRID_LEGEND}</p><div class="gclasses">${rows}<span><i style="background:${FEW_COLOR}"></i>Few buildings</span><span class="wide"><i style="background:${DRY_COLOR};box-shadow:inset 0 0 0 1px ${DRY_LINE}"></i>${DRY_LABEL}</span></div></div>`;
  }
  function setWhy(on) { why = on; applyLayers(); refreshBuildings(); drawProjects(); }
  $('legend').addEventListener('change', (e) => {
    if (e.target.id === 'why') setWhy(e.target.checked);
    if (e.target.id === 'links') { showLinks = e.target.checked; applyLayers(); drawProjects(); }
  });

  async function refreshBuildings() {
    if (!mapReady || !man) return;
    renderLegend();
    if (map.getZoom() < FADE_ZOOM) return;
    const b = map.getBounds();
    const [x0, y0] = toUtm17(b.getWest(), b.getSouth());
    const [x1, y1] = toUtm17(b.getEast(), b.getNorth());
    const box = tilesForBox(x0, y0, x1, y1, man.tile_m);
    const keys = box.filter((k) => store.byKey.has(k)).slice(0, MAX_VIEW_TILES);
    const dkeys = box.filter((k) => dryStore.byKey.has(k)).slice(0, MAX_VIEW_TILES);   // always (D-231)
    await Promise.all([store.ensure(keys), dryStore.ensure(dkeys)]);
    if (removed) return;
    const features = [];
    for (const k of keys) {
      if (!tileFeatures.has(k)) {
        const t = store.tiles.get(k);
        const c = t.cols;
        const f = new Array(t.n);
        for (let i = 0; i < t.n; i += 1) {
          f[i] = { type: 'Feature', properties: { eyd: c.eyd_mid[i], k, i }, geometry: { type: 'Point', coordinates: [c.lon[i], c.lat[i]] } };
        }
        tileFeatures.set(k, f);
      }
      features.push(...tileFeatures.get(k));
    }
    map.getSource('wi-buildings').setData({ type: 'FeatureCollection', features });
    const dry = [];
    for (const k of dkeys) {
      if (!dryFeatures.has(k)) {
        const t = dryStore.tiles.get(k);
        const c = t.cols;
        const f = new Array(t.n);
        for (let i = 0; i < t.n; i += 1) {
          f[i] = { type: 'Feature', properties: { dk: k, i, ng: noGround(c.ground[i]) ? 1 : 0 }, geometry: { type: 'Point', coordinates: [c.lon[i], c.lat[i]] } };
        }
        dryFeatures.set(k, f);
      }
      dry.push(...dryFeatures.get(k));
    }
    ngInView = dry.some((f) => f.properties.ng === 1);   // legend line only when one is loaded (D-233)
    map.getSource('wi-dry').setData({ type: 'FeatureCollection', features: dry });
    renderLegend();
  }
  map.on('moveend', () => { refreshBuildings(); });
  map.on('zoomend', renderLegend);

  // ---------------------------------------------------------------- projects
  function newProject(kind, extra) {
    counter += 1;
    const p = { uid: counter, kind, name: kind === 'seawall' ? `Seawall ${counter}` : `Raise homes ${counter}`, costEdited: false, cost: 0, res: null, ...extra };
    projects.push(p);
    sel = projects.length - 1;
    if (!$('hint').hidden) hideHint();
    return p;
  }

  function shoreDistance(line) {
    let best = Infinity;
    const pts = line.map(([lo, la]) => toUtm17(lo, la));
    for (const [x, y] of pts) for (const s of shoreUtm) best = Math.min(best, pointLineDist(x, y, s));
    return best;
  }

  async function compute(p) {
    const t0 = performance.now();
    if (p.kind === 'seawall') {
      // a drawn wall is placed on FEMA's coastal shoreline, as Part 2 placed real walls (D-200); the examples are on it already
      if (!p.onShore) {
        // after an end is dragged the wall follows the shoreline between its two ends (D-232); otherwise it is centred
        // on the shoreline nearest the drawn line with the drawn length (D-200)
        const snap = p.endsMode ? wallBetween(p.drawn[0], p.drawn[p.drawn.length - 1], shoreLL, shoreUtm, MAX_SHORE_M)
          : snapToShore(p.drawn, shoreLL, shoreUtm, MAX_SHORE_M);
        p.line = snap ? snap.line : p.drawn;
        p.snapM = snap ? snap.movedM : null;
      }
      // the input is the top in ft NAVD88, like the storm levels; how tall that is above the ground is shown only (D-227)
      p.ground = wallGround(shoreGround, shoreUtm, p.line, man.seawall, p.crest);
      p.lowStretches = groundAboveTop(shoreGround, shoreUtm, shoreLL, p.ground, p.crest);   // D-232
      await store.ensure(seawallTileKeys(p.line, man));
      // the reason for every flooding building near the wall, same rule as Module C (D-204)
      const whyRes = seawallReasons(store.tiles, p.line, p.crest, ctx);
      p.res = whyRes.res;
      p.reasons = whyRes.items;
      p.reasonCounts = whyRes.counts;              // buildings (D-218)
      p.buildingReason = whyRes.buildingReason;
      p.reasonOf = new Map(whyRes.items.map((q) => [`${q.key}|${q.i}`, q]));
      p.lengthFt = p.res.lengthM / FT;
      // with dragged ends, the farther end decides the "too far from the coast" warning (D-201, D-232)
      p.shoreM = p.endsMode ? Math.max(shoreDistance([p.drawn[0]]), shoreDistance([p.drawn[p.drawn.length - 1]])) : shoreDistance(p.drawn || p.line);
      if (!p.costEdited) p.cost = Math.round(p.lengthFt * SETTINGS.seawall.unitCost);
    } else {
      if (p.mode === 'area') {
        const xs = p.ring.map((q) => toUtm17(q[0], q[1]));
        await store.ensure(tilesForBox(Math.min(...xs.map((q) => q[0])), Math.min(...xs.map((q) => q[1])),
          Math.max(...xs.map((q) => q[0])), Math.max(...xs.map((q) => q[1])), man.tile_m));
        p.picks = topHomes(store.tiles, p.ring, p.n, ctx);
        p.ranked = p.picks.ranked;
        p.available = p.picks.available;
      } else if (p.mode === 'ids') {
        await store.ensure(p.tiles);
        p.picks = picksForIds(new Map(p.tiles.map((k) => [k, store.tiles.get(k)]).filter(([, t]) => t)), p.fd_ids);
      }
      p.res = elevate(store.tiles, p.picks || [], p.raise, ctx, { keepPer: true });
      p.homes = (p.picks || []).length;
      if (!p.costEdited) p.cost = p.homes * SETTINGS.elevation.unitCost;
    }
    p.totalMs = performance.now() - t0;
    return p;
  }

  async function update(p, { fromDrag = false } = {}) {
    if (!man) return;
    await compute(p);
    if (removed) return;
    if (fromDrag) dragTimes.push({ kind: p.kind, engineMs: p.res.ms, totalMs: p.totalMs });
    drawProjects();
    renderResults();
  }

  function projectCenter(p) {
    let pts = [];
    if (p.kind === 'seawall') pts = p.line;
    else if (p.mode === 'area') pts = p.ring;
    else pts = (p.res?.perBuilding || []).map((q) => [q.lon, q.lat]);
    if (!pts || !pts.length) return null;
    const lo = pts.map((q) => q[0]); const la = pts.map((q) => q[1]);
    return [(Math.min(...lo) + Math.max(...lo)) / 2, (Math.min(...la) + Math.max(...la)) / 2];
  }

  // One numbered marker per project, visible at every zoom (the project chips use the same numbers).
  // They are page elements rebuilt from the project list on every draw, not a map text layer: Mapbox kept
  // drawing old numbers after the list changed (D-214), so this view owns them and removes them itself.
  let markers = [];
  function drawMarkers() {
    for (const mk of markers) mk.remove();
    markers = markerList(projects, sel, projectCenter).map((m) => {
      const el = document.createElement('button');
      el.type = 'button';
      el.className = `wi-mark${m.sel ? ' sel' : ''}`;
      el.textContent = String(m.num);
      el.setAttribute('aria-label', `Project ${m.num}: ${m.name}`);
      el.addEventListener('click', (ev) => {
        ev.stopPropagation();
        if (drawing) return;
        selectProject(m.k);
      });
      return new mapboxgl.Marker({ element: el }).setLngLat(m.at).addTo(map);
    });
  }

  /** Fit the map to one project, leaving room for the side column (D-217). */
  function focusProject(p, duration = 600) {
    if (!p) return;
    let pts = [];
    if (p.kind === 'seawall') {
      // the wall and the buildings it protects, so both are in view
      pts = [...(p.line || []), ...(p.reasons || []).filter((q) => q.reason === 'protected').map((q) => {
        const c = store.tiles.get(q.key).cols; return [c.lon[q.i], c.lat[q.i]];
      })];
    } else if (p.mode === 'area') pts = p.ring || [];
    else pts = (p.res?.perBuilding || []).map((q) => [q.lon, q.lat]);
    if (!pts.length) return;
    const lo = pts.map((q) => q[0]); const la = pts.map((q) => q[1]);
    map.fitBounds([[Math.min(...lo), Math.min(...la)], [Math.max(...lo), Math.max(...la)]], { padding: sidePad(), maxZoom: 15.5, duration });
  }
  function selectProject(k, { zoom = true } = {}) {
    sel = k; editingCost = false;
    drawProjects(); renderResults();
    if (zoom) focusProject(projects[k]);
  }

  function drawProjects() {
    if (!mapReady) return;
    const walls = []; const areas = []; const hits = []; const lows = []; const ends = [];
    projects.forEach((p, k) => {
      const isSel = k === sel;
      if (p.kind === 'seawall' && p.line) walls.push({ type: 'Feature', properties: { k, sel: isSel, ghost: false }, geometry: { type: 'LineString', coordinates: p.line } });
      // the drawn line is not shown once the wall is placed (D-232); a wall that could not be placed stays where drawn
      if (p.kind === 'seawall' && p.line) for (const c of p.lowStretches || []) lows.push({ type: 'Feature', properties: { k }, geometry: { type: 'LineString', coordinates: c } });
      if (p.kind === 'seawall' && p.line && isSel) {
        ends.push({ type: 'Feature', properties: { k, end: 0 }, geometry: { type: 'Point', coordinates: p.line[0] } });
        ends.push({ type: 'Feature', properties: { k, end: 1 }, geometry: { type: 'Point', coordinates: p.line[p.line.length - 1] } });
      }
      if (p.kind === 'elevation' && p.mode === 'area') areas.push({ type: 'Feature', properties: { k, sel: isSel }, geometry: { type: 'Polygon', coordinates: [[...p.ring, p.ring[0]]] } });
      if (p.kind === 'elevation') {
        const seenB = new Set();
        for (const q of p.res?.perBuilding || []) if (!seenB.has(q.b) && seenB.add(q.b)) hits.push({ type: 'Feature', properties: { t: 'raised', k, bk: q.key, bi: q.i }, geometry: { type: 'Point', coordinates: [q.lon, q.lat] } });
      }
      if (p.kind === 'seawall' && p.reasons) {
        // one dot per building (D-218): the first record of each building, coloured by the building's reason
        const done = new Set();
        for (const q of p.reasons) {
          if (done.has(q.b) || p.buildingReason.get(q.b) !== 'protected') continue;
          done.add(q.b);
          const c = store.tiles.get(q.key).cols;
          hits.push({ type: 'Feature', properties: { t: 'protected', k, bk: q.key, bi: q.i }, geometry: { type: 'Point', coordinates: [c.lon[q.i], c.lat[q.i]] } });
        }
      }
    });
    map.getSource('wi-walls').setData({ type: 'FeatureCollection', features: walls });
    map.getSource('wi-wall-low').setData({ type: 'FeatureCollection', features: lows });
    if (!drag?.end) map.getSource('wi-ends').setData({ type: 'FeatureCollection', features: ends });
    map.getSource('wi-areas').setData({ type: 'FeatureCollection', features: areas });
    map.getSource('wi-hit').setData({ type: 'FeatureCollection', features: hits });
    const ps = projects[sel];
    const rs = []; const links = [];
    if (why && ps?.kind === 'seawall' && ps.reasons) {
      const done = new Set();
      for (const q of ps.reasons) {
        if (done.has(q.b)) continue;   // one dot and one line to nearest water per building (D-218)
        done.add(q.b);
        const reason = ps.buildingReason.get(q.b);
        const t = store.tiles.get(q.key);
        const at = [t.cols.lon[q.i], t.cols.lat[q.i]];
        rs.push({ type: 'Feature', properties: { r: reason, k: q.key, i: q.i }, geometry: { type: 'Point', coordinates: at } });
        if (showLinks && BEHIND_WALL.has(reason)) {
          const w = nearestWater(t, q.i, man);
          if (w.at) links.push({ type: 'Feature', properties: { r: reason }, geometry: { type: 'LineString', coordinates: [at, w.at] } });
        }
      }
    }
    map.getSource('wi-reason').setData({ type: 'FeatureCollection', features: rs });
    map.getSource('wi-links').setData({ type: 'FeatureCollection', features: links });
    renderLegend();
    drawMarkers();
    const d = [];
    if (drawing && drawing.pts.length) {
      const pts = drawing.kind === 'area' && drawing.pts.length > 2 ? [...drawing.pts, drawing.pts[0]] : drawing.pts;
      if (pts.length > 1) d.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: pts } });
      drawing.pts.forEach((q) => d.push({ type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: q } }));
    }
    map.getSource('wi-draft').setData({ type: 'FeatureCollection', features: d });
  }

  // ---------------------------------------------------------------- results (one compact card, D-208)
  function renderProjectList() {
    if (projects.length < 2) { $('projects').innerHTML = ''; return; }
    $('projects').innerHTML = `<div class="chips-row">${projects.map((p, k) => (
      `<button type="button" data-sel="${k}" class="pchip ${k === sel ? 'on' : ''}" title="${esc(p.name)}">${k + 1} · ${p.res ? `${money(p.res.avoided.mid)}/yr` : '…'}</button>`)).join('')}
      <button type="button" class="btn small ghost" id="clear-all">Clear all</button></div>`;
  }

  /** Warnings and notes: one icon and one line each; the full text on hover or tap (data-tip). */
  function chip(kind, short, full) {
    return `<button type="button" class="wchip ${kind}" data-tip="${esc(full)}"><span class="ic" aria-hidden="true">${kind === 'warn' ? '!' : 'i'}</span>${esc(short)}</button>`;
  }

  function renderResults() {
    renderProjectList();
    const p = projects[sel];
    const el = $('results');
    if (!p || !p.res) { el.hidden = true; el.innerHTML = ''; return; }
    el.hidden = false;
    const r = p.res;
    const s = SETTINGS[p.kind];
    if (p.kind === 'elevation' && p.mode === 'area') $('n-homes').value = String(p.n);
    if (p.kind === 'seawall') { $('crest').value = String(p.crest); $('crest-out').textContent = `${p.crest} ft`; crestTip(p); }
    else { $('raise').value = String(p.raise); $('raise-out').textContent = `${p.raise} ft`; }
    const b7 = benefitPerDollar(p.kind, r.avoided.mid, p.cost, SETTINGS.rates.main);
    const b3 = benefitPerDollar(p.kind, r.avoided.mid, p.cost, SETTINGS.rates.sensitivity);
    const b7lo = benefitPerDollar(p.kind, r.avoided.low, p.cost, SETTINGS.rates.main);
    const b7hi = benefitPerDollar(p.kind, r.avoided.high, p.cost, SETTINGS.rates.main);
    // cost range (D-228): seawalls at the typical cost only; a higher cost gives a lower benefit per dollar
    const costRange = p.kind === 'seawall' && !p.costEdited && s.unitCostLow
      ? { lo: p.lengthFt * s.unitCostLow, hi: p.lengthFt * s.unitCostHigh } : null;
    const b7cHi = costRange ? benefitPerDollar(p.kind, r.avoided.mid, costRange.lo, SETTINGS.rates.main) : NaN;
    const b7cLo = costRange ? benefitPerDollar(p.kind, r.avoided.mid, costRange.hi, SETTINGS.rates.main) : NaN;
    const chips = [];
    const notes = [];
    let what;
    if (p.kind === 'seawall') {
      what = `${fmt(p.lengthFt)} ft long · top ${p.crest} ft NAVD88`;
      const g = p.ground;
      const gc = groundChip(g);   // D-234: says when the points were skipped, not missing
      if (gc) chips.push(chip('info', gc.short, gc.full));

      if (p.lengthFt < SHORT_WALL_FT) chips.push(chip('warn', 'Short wall: result may be too high', 'Under 200 ft. Water going around the ends of the wall is not modelled, so the result is likely too high.'));
      if (p.snapM == null && p.shoreM > MAX_SHORE_M) {
        chips.push(chip('warn', 'Too far from the coast to value', `This line is ${(p.shoreM / 1000).toFixed(1)} km from FEMA's coastal shoreline (the blue line along the bay and ocean). FEMA's coastal study does not cover the water here (a river, canal or lake), so the model cannot value this wall.`));
      }
      if (r.protectedMedianDistM != null && r.protectedMedianDistM > 600) {
        chips.push(chip('warn', 'Credited buildings are far from the wall', `Half the buildings credited to this wall are more than ${fmt(r.protectedMedianDistM)} m from it. That can be right on low ground, but check for small canals or creeks near them: FEMA's water lines miss some.`));
      }
      if (p.snapM > 5) {
        chips.push(chip('info', 'Moved onto the coast line', `Placed on FEMA's coastal shoreline, ${fmt(p.snapM)} m from where you drew it: the model can only test a wall on that line. Drag the wall's ends to change where it starts and stops.`));
        notes.push(`Moved ${fmt(p.snapM)} m onto FEMA's coastal shoreline.`);
      }
      if (r.removedByInnerWater > 0) {
        chips.push(chip('info', `${plural(r.removedByInnerWater, 'building', 'buildings')} reached by canals not counted`, `${plural(r.removedByInnerWater, 'flooding building', 'flooding buildings')} behind the wall ${r.removedByInnerWater === 1 ? 'is' : 'are'} not counted, because a canal, creek or inner waterway is nearer than the shore, so water would reach ${r.removedByInnerWater === 1 ? 'it' : 'them'} around the wall.${r.removedByCapOnly ? ` ${fmt(r.removedByCapOnly)} more ${r.removedByCapOnly === 1 ? 'is' : 'are'} over 1 km from the wall.` : ''} Turn on Show why to see them.`));
      }
    } else {
      what = `${plural(p.homes, 'home', 'homes')}, raised ${p.raise} ft`;
      if (!p.homes) chips.push(chip('warn', p.mode === 'area' ? 'No flooding homes in this area' : 'No homes chosen yet', p.mode === 'area' ? 'No single-family homes that flood are inside this area. Draw a larger area or move it.' : 'Zoom in and click buildings to add them.'));
    }
    const areaLine = p.kind === 'elevation' && p.mode === 'area' && p.available
      ? `<p class="line">The ${p.homes === 1 ? 'most damaged' : `${fmt(p.homes)} most damaged`} of ${plural(p.available, 'flooding home', 'flooding homes')} here.${p.homes < p.available ? ` <button type="button" class="linkbtn" id="raise-all">Raise all ${fmt(p.available)}</button>` : ''}</p>` : '';
    const usd = (v) => `$${v.toLocaleString('en-US')}`;
    const unit = p.kind === 'seawall'
      ? `${usd(s.unitCost)} per foot of wall: median of 5 local public seawall projects (2025 dollars); range ${usd(s.unitCostLow)} to ${usd(s.unitCostHigh)} per foot (25th to 75th percentile). Same cost for every height.` : `$${SETTINGS.elevation.unitCost.toLocaleString('en-US')} per home (median FEMA home-raising grant in South Florida, 2025 dollars)`;
    const good = b7 >= 1;
    const share = r.valueBasePublished > 0 ? r.valueChangePublished / r.valueBasePublished : 0;
    el.innerHTML = `
      <div class="rhead"><div><b>${esc(p.name)}</b><span class="muted"> · ${what}</span></div><button type="button" class="linkbtn" id="remove">Remove</button></div>
      <p class="headline">Prevents about <b>${money(r.avoided.mid)}</b> a year in flood damage</p>
      ${p.note ? `<p class="exnote">${esc(p.note)}</p>` : ''}
      ${p.kind === 'seawall' ? heightHtml(p.ground) : ''}
      ${areaLine}
      <div class="three">
        <div><span class="n">${fmt(r.buildingsProtected)}</span><span class="l">buildings protected</span></div>
        <div title="${esc(RESIDENTS_TOOLTIP)}"><span class="n">${fmt(r.residentsProtected)}</span><span class="l">estimated residents protected${r.residentsUnavailable ? ` <span class="muted">(${fmt(r.residentsUnavailable)} ${r.residentsUnavailable === 1 ? 'building' : 'buildings'} without data)</span>` : ''}</span></div>
        <div class="bcr ${good ? 'good' : 'poor'}"><span class="n">${ratio(b7)}</span><span class="l">back per $1</span><span class="badge">${good ? 'Pays back' : 'Does not pay back'}</span></div>
      </div>
      <div class="costrow">${editingCost
        ? `<label>Cost $<input type="number" id="cost" min="0" step="1000" value="${Math.round(p.cost)}" aria-label="Project cost in dollars"></label><button type="button" class="btn small" id="cost-done">Done</button>`
        : `Cost <b>${money(p.cost)}</b><button type="button" class="pencil" id="cost-edit" aria-label="Edit the cost" title="Edit the cost">✎</button>${p.costEdited ? '<span class="muted">(your cost)</span>' : ''}`}</div>
      <p class="basis">Based on 5 storm sizes, from the 10-year to the 500-year flood.</p>
      ${chips.length ? `<div class="chips">${chips.join('')}</div>` : ''}
      <details class="more" id="res-details"><summary>Details</summary>
        <table class="kv">
          <tr><th>Damage prevented a year</th><td>${money(r.avoided.mid)} middle; ${money(r.avoided.low)} to ${money(r.avoided.high)} low to high <span class="tag est">estimated</span></td></tr>
          <tr><th>Damage today, these buildings</th><td>${money(r.before.mid)} a year</td></tr>
          <tr><th>Use records</th><td>${fmt(r.recordsProtected)} use records protected, ${fmt(r.recordsAffected)} checked. The national structure inventory splits a building with several uses (shops below flats, say) into one record per use at the same point; counts above are buildings, dollars add up every record (D-218).</td></tr>
          <tr><th>Back per $1 at 7%</th><td>${ratio(b7)} (FEMA rate since 2025; ${ratio(b7lo)} to ${ratio(b7hi)} low to high)</td></tr>
          ${costRange ? `<tr><th>With the cost range</th><td>${ratio(b7cLo)} to ${ratio(b7cHi)} at 7% (cost ${money(costRange.hi)} to ${money(costRange.lo)}, middle damage)</td></tr>` : ''}
          <tr><th>Back per $1 at 3.1%</th><td>${ratio(b3)} (FEMA rate in 2023 and 2024, shown for comparison)</td></tr>
          <tr><th>Project life</th><td>${s.life} years (FEMA)${s.maint ? `; upkeep ${s.maint * 100}% of the cost a year <span class="tag asm">assumed</span>` : '; no upkeep'}</td></tr>
          <tr><th>Cost source</th><td>${unit} <span class="tag asm">assumed</span>${p.costEdited ? ' <button type="button" class="linkbtn" id="cost-reset">Use the typical cost</button>' : ''}</td></tr>
          <tr><th>Property value</th><td>About zero from local Miami-Dade sales <span class="tag est">estimated</span>. If homes gained value as in a published Miami study (about 3% for the 100-year flood zone): ${money(r.valueChangePublished)}${r.valueBasePublished > 0 ? ` (${(100 * share).toFixed(1)}% of these homes' value)` : ''} <span class="tag asm">assumed</span>. Kept out of benefit per dollar.</td></tr>
        </table>
        ${Math.abs(share) > 0.05 ? '<p class="warn">The property value figure is well above the 3% the study found: the scenario stretches that discount to homes with far more damage than a typical flood-zone home. Treat it as an upper bound.</p>' : ''}
        ${notes.map((n) => `<p class="muted">${esc(n)}</p>`).join('')}
        <p class="muted">Computed in ${r.ms.toFixed(1)} ms in your browser (${fmt(r.buildingsAffected)} buildings rerun${p.kind === 'seawall' ? `, ${fmt(r.candidates)} checked` : ''}).</p>
      </details>`;
    if (editingCost) { const i = $('cost'); i.focus(); i.select(); }
  }

  // ---------------------------------------------------------------- controls
  function setTool(t) {
    cancelDrawing();
    // Examples is a tab of its own: leaving it takes the examples away and brings back the user's projects
    const change = tabChange(tool, t);
    if (change.leaveExamples) leaveExamples();
    tool = change.next;
    document.querySelectorAll('[data-tool]').forEach((b) => { const on = b.dataset.tool === tool; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
    $('tool-seawall').hidden = tool !== 'seawall';
    $('tool-elevation').hidden = tool !== 'elevation';
    renderElevHelp();
    applyLayers();
    if (change.enterExamples) loadExamples();
  }

  function leaveExamples() {
    projects.length = 0;
    projects.push(...projectsAfterExamples(ownProjects));
    ownProjects = null;
    sel = projects.length - 1;
    if (cardPopup) cardPopup.remove();
    drawProjects();
    renderResults();
  }

  function renderElevHelp() {
    document.querySelectorAll('[data-emode]').forEach((b) => { const on = b.dataset.emode === emode; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
    $('n-field').hidden = emode !== 'area';
    $('elev-draw').textContent = emode === 'area' ? 'Draw an area' : 'Choose homes';
    $('elev-help').textContent = emode === 'area'
      ? 'Click the corners of an area, then double-click.'
      : `Zoom in and click buildings to add or remove them.`;
  }

  function cancelDrawing() {
    const wasWall = drawing?.kind === 'wall';
    drawing = null;
    map.doubleClickZoom.enable();
    map.getCanvas().style.cursor = '';
    $('wall-draw').classList.remove('active'); $('elev-draw').classList.remove('active');
    $('wall-finish').hidden = true; $('elev-finish').hidden = true;
    status('');
    if (mapReady) { drawProjects(); if (wasWall) applyLayers(); }
  }

  function startDrawing(kind) {
    if (!man) return;
    cancelDrawing();
    drawing = { kind, pts: [] };
    cardPopup.remove();
    map.doubleClickZoom.disable();
    map.getCanvas().style.cursor = 'crosshair';
    if (kind === 'wall') { $('wall-draw').classList.add('active'); $('wall-finish').hidden = false; status('Click along the coast; double-click to finish'); applyLayers(); }
    if (kind === 'area') { $('elev-draw').classList.add('active'); $('elev-finish').hidden = false; status('Click the corners; double-click to finish'); }
    if (kind === 'click') {
      $('elev-draw').classList.add('active'); $('elev-finish').hidden = false;
      newProject('elevation', { mode: 'click', picks: [], raise: Number($('raise').value) });
      update(projects[sel]);
      status(map.getZoom() < BUILDING_ZOOM ? 'Zoom in to see buildings, then click them' : 'Click buildings to add or remove them');
    }
  }

  function finishDrawing() {
    if (!drawing) return;
    const d = drawing;
    cancelDrawing();
    if (d.kind === 'wall' && d.pts.length >= 2) {
      update(newProject('seawall', { drawn: d.pts, crest: Number($('crest').value) }));
    } else if (d.kind === 'area' && d.pts.length >= 3) {
      update(newProject('elevation', { mode: 'area', ring: d.pts, n: Math.max(1, Math.round(Number($('n-homes').value) || 1)), raise: Number($('raise').value) }));
    }
  }

  async function loadExamples() {
    if (!man) return;
    cancelDrawing();
    ownProjects = setAside(projects, ownProjects);
    projects.length = 0;
    for (const e of examples) {
      if (e.kind === 'seawall') newProject('seawall', { example: true, name: e.label, line: e.line, drawn: e.line, onShore: true, snapM: 0, crest: e.crest_ft, note: e.note });
      else newProject('elevation', { example: true, name: e.label, mode: 'ids', fd_ids: e.fd_ids, tiles: e.tiles, raise: e.raise_ft });
    }
    await Promise.all(projects.map((p) => compute(p)));
    if (removed || tool !== 'examples') return; // the user left the tab while the examples were loading
    sel = 0;
    drawProjects();
    renderResults();
    // zoom to the selected example (project 1); the chips and numbered markers lead to the others (D-217)
    focusProject(projects[0]);
  }

  function toggleAbout(open) {
    const a = $('about');
    a.hidden = open === undefined ? !a.hidden : !open;
    $('about-btn').setAttribute('aria-expanded', String(!a.hidden));
    $('about-btn').classList.toggle('on', !a.hidden);
    if (!a.hidden) a.scrollIntoView({ block: 'nearest' });
  }

  function onPanelClick(e) {
    const t = e.target;
    if (t.closest('[data-tool]')) setTool(t.closest('[data-tool]').dataset.tool);
    else if (t.closest('[data-emode]')) { emode = t.closest('[data-emode]').dataset.emode; cancelDrawing(); renderElevHelp(); }
    else if (t.closest('[data-top]')) {
      // rule height (D-232): Miami-Dade County's 6.0 ft minimum (one button; the tooltip explains stricter local rules)
      const v = Number(t.closest('[data-top]').dataset.top);
      $('crest').value = String(v); $('crest-out').textContent = `${v} ft`;
      const p = projects[sel];
      if (p?.kind === 'seawall') { p.crest = v; update(p); }
    } else if (t.id === 'wall-draw') startDrawing('wall');
    else if (t.id === 'elev-draw') startDrawing(emode === 'area' ? 'area' : 'click');
    else if (t.id === 'wall-finish' || t.id === 'elev-finish') { if (drawing) finishDrawing(); else cancelDrawing(); }
    else if (t.id === 'about-btn') toggleAbout();
    else if (t.id === 'about-close') toggleAbout(false);
    else if (t.id === 'hint-close') hideHint();
    else if (t.id === 'tour-btn' || t.id === 'hint-tour') { hideHint(); tour.start(); }
    else if (t.id === 'clear-all') { cancelDrawing(); projects.length = 0; sel = -1; drawProjects(); renderResults(); }
    else if (t.id === 'remove') { projects.splice(sel, 1); sel = projects.length - 1; drawProjects(); renderResults(); }
    else if (t.id === 'raise-all') { const p = projects[sel]; p.n = p.available; $('n-homes').value = String(p.n); update(p); }
    else if (t.id === 'cost-edit') { editingCost = true; renderResults(); }
    else if (t.id === 'cost-done') { editingCost = false; renderResults(); }
    else if (t.id === 'cost-reset') { const p = projects[sel]; p.costEdited = false; update(p); }
    else if (t.closest('[data-sel]')) selectProject(Number(t.closest('[data-sel]').dataset.sel));
  }
  const panel = root.querySelector('.side');
  panel.addEventListener('click', onPanelClick);

  function onPanelInput(e) {
    const t = e.target;
    const p = projects[sel];
    if (t.id === 'crest') { $('crest-out').textContent = `${Number(t.value)} ft`; if (p?.kind === 'seawall') { p.crest = Number(t.value); update(p); } }
    if (t.id === 'mpoints') { showPoints = t.checked; applyLayers(); }
    if (t.id === 'raise') { $('raise-out').textContent = `${t.value} ft`; if (p?.kind === 'elevation') { p.raise = Number(t.value); update(p); } }
    if (t.id === 'n-homes' && p?.kind === 'elevation' && p.mode === 'area') { p.n = Math.max(1, Math.round(Number(t.value) || 1)); update(p); }
  }
  function onPanelChange(e) {
    if (e.target.id !== 'cost') return;
    const p = projects[sel];
    if (!p) return;
    p.cost = Math.max(0, Number(e.target.value) || 0);
    p.costEdited = true;
    editingCost = false;
    renderResults();
  }
  function onPanelKey(e) { if (e.target.id === 'cost' && e.key === 'Enter') e.target.blur(); }
  panel.addEventListener('input', onPanelInput);
  panel.addEventListener('change', onPanelChange);
  panel.addEventListener('keydown', onPanelKey);
  renderElevHelp();

  // ---------------------------------------------------------------- tooltips: hover, focus or tap (data-tip)
  const tipbox = $('tipbox');
  let tipFor = null;
  function showTip(el) {
    tipFor = el;
    tipbox.textContent = el.dataset.tip;
    tipbox.hidden = false;
    const r = el.getBoundingClientRect();
    const w = Math.min(280, window.innerWidth - 24);
    tipbox.style.width = `${w}px`;
    tipbox.style.left = `${Math.max(12, Math.min(r.left, window.innerWidth - w - 12))}px`;
    const below = r.bottom + 6;
    tipbox.style.top = `${below + tipbox.offsetHeight > window.innerHeight - 8 ? r.top - tipbox.offsetHeight - 6 : below}px`;
  }
  function hideTip() { tipFor = null; tipbox.hidden = true; }
  const onOver = (e) => { const el = e.target.closest?.('[data-tip]'); if (el && el !== tipFor) showTip(el); };
  const onOut = (e) => { const el = e.target.closest?.('[data-tip]'); if (el && !el.contains(e.relatedTarget)) hideTip(); };
  const onTap = (e) => { const el = e.target.closest?.('[data-tip]'); if (el) { if (tipFor === el) hideTip(); else showTip(el); } else if (tipFor) hideTip(); };
  root.addEventListener('mouseover', onOver);
  root.addEventListener('mouseout', onOut);
  root.addEventListener('focusin', onOver);
  root.addEventListener('focusout', hideTip);
  root.addEventListener('click', onTap);

  // ---------------------------------------------------------------- map interaction
  map.on('click', (e) => {
    if (!mapReady) return;
    if (e.originalEvent?.target?.closest?.('.wi-mark')) return; // a project marker handles its own click
    if (drawing && (drawing.kind === 'wall' || drawing.kind === 'area')) {
      drawing.pts.push([e.lngLat.lng, e.lngLat.lat]);
      drawProjects();
      return;
    }
    if (drawing && drawing.kind === 'click') {
      const f = map.queryRenderedFeatures(e.point, { layers: ['wi-buildings'] })[0];
      if (!f) return;
      const p = projects[sel];
      const { k, i } = f.properties;
      const j = p.picks.findIndex((q) => q.key === k && q.i === i);
      if (j >= 0) p.picks.splice(j, 1); else p.picks.push({ key: k, i });
      update(p);
      return;
    }
    const f = map.queryRenderedFeatures(e.point, { layers: ['wi-walls'] })[0];
    if (f && f.properties.k != null) { sel = Number(f.properties.k); drawProjects(); renderResults(); return; }
    const layers = ['wi-hit', 'wi-reason', 'wi-buildings', 'wi-dry'].filter((l) => map.getLayoutProperty(l, 'visibility') !== 'none');
    const b = map.queryRenderedFeatures(e.point, { layers })[0];
    if (b && b.layer.id === 'wi-hit') { showCard(b.properties.bk, b.properties.bi); return; }
    if (b && b.properties.dk == null && b.properties.k != null && b.properties.i != null) { showCard(b.properties.k, b.properties.i); return; }
    if (b) { cardPopup.remove(); showDry(b, e.lngLat); return; }
    cardPopup.remove();
    const a = map.queryRenderedFeatures(e.point, { layers: ['wi-areas-fill'] })[0];
    if (a && a.properties.k != null) { sel = Number(a.properties.k); drawProjects(); renderResults(); return; }
    const g = grid && map.getZoom() < BUILDING_ZOOM && map.queryRenderedFeatures(e.point, { layers: ['wi-grid'] })[0];
    if (g) {
      // below the tap in the top half of the screen, so it does not slide under the toolbar on phones
      popup.remove(); if (gridPopup) gridPopup.remove();
      const anchor = e.point.y < map.getContainer().clientHeight / 2 ? 'top' : 'bottom';
      gridPopup = new mapboxgl.Popup({ anchor, closeButton: true, closeOnClick: true, className: 'tip', offset: 10, maxWidth: '280px' })
        .setLngLat(e.lngLat).setHTML(cellHtml(grid.cells[g.properties.id], grid.few_min)).addTo(map);
    }
  });

  // ---------------------------------------------------------------- building cards (D-204, short layout D-208)
  /** Every record of the building at this point: one per use (D-218). */
  function usesOf(t, i) {
    const out = [];
    for (let j = 0; j < t.n; j += 1) if (t.cols.x[j] === t.cols.x[i] && t.cols.y[j] === t.cols.y[i]) out.push(j);
    return out;
  }
  /** Each use with its own damage before and after the project, and the building totals (D-218). */
  function addUses(card, t, opts, raised) {
    const js = usesOf(t, card.i);
    if (js.length < 2) return card;
    card.uses = js.map((j) => {
      const e = explainBuilding(t, j, ctx, opts);
      const after = raised && !raised(j) ? e.eydBefore : e.eydAfter;
      return { label: buildingType(man.lists.occtype[t.cols.occ[j]]), code: man.lists.occtype[t.cols.occ[j]], id: t.cols.fd_id[j], before: e.eydBefore, after };
    });
    card.total = { before: card.uses.reduce((a, u) => a + u.before, 0), after: card.uses.reduce((a, u) => a + u.after, 0) };
    card.title = `Building with ${js.length} uses`;
    return card;
  }
  function makeCard(key, i) {
    const card = makeCardOne(key, i);
    const t = store.tiles.get(key);
    const p = projects[sel];
    if (card.kind === 'seawall') return addUses(card, t, { crestFt: p.crest, protectedRow: card.behind && t.cols.ground[i] < p.crest });
    if (card.kind === 'elevation') {
      const picked = new Set((p.picks || []).filter((q) => q.key === key).map((q) => q.i));
      return addUses(card, t, { raiseFt: p.raise }, (j) => picked.has(j));
    }
    return addUses(card, t, {});
  }
  function makeCardOne(key, i) {
    const t = store.tiles.get(key);
    const p = projects[sel];
    const title = `Building ${t.cols.fd_id[i]}`;
    if (p?.kind === 'seawall' && p.reasonOf?.has(`${key}|${i}`)) {
      // the building's reason: protected if any of its uses is (D-218)
      const q = { ...p.reasonOf.get(`${key}|${i}`), reason: p.buildingReason?.get(buildingId(key, t, i)) || p.reasonOf.get(`${key}|${i}`).reason };
      const behind = q.reason === 'protected' || q.reason === 'overtopped';
      const water = nearestWater(t, i, man);
      const ex = explainBuilding(t, i, ctx, { crestFt: p.crest, protectedRow: behind && t.cols.ground[i] < p.crest });
      return { key, i, kind: 'seawall', behind, color: REASON_STYLE[q.reason].color, title,
        sentence: shortSentence(q.reason, water, ex), why: reasonSentence(q.reason, water, p.crest),
        facts: facts(t, i, man, { distWallM: q.distWallM }), ex };
    }
    if (p?.kind === 'elevation') {
      const picked = (p.picks || []).some((q) => q.key === key && q.i === i);
      let rank; let sentence; let whyText = '';
      if (p.mode === 'area') {
        const r = (p.ranked || []).findIndex((q) => q.key === key && q.i === i);
        if (r >= 0) {
          rank = `${fmt(r + 1)} of ${fmt(p.ranked.length)} flooding single-family homes in the area`;
          sentence = picked ? `Raised: it is among the ${fmt(p.n)} most damaged homes in the area.` : `Not raised: it ranks ${fmt(r + 1)} by damage, outside the top ${fmt(p.n)}.`;
          if (!picked) whyText = 'The table shows what raising it would do.';
        } else {
          sentence = 'Not a candidate: only single-family homes are raised in an area.';
          whyText = "The typical cost comes from FEMA grants for single-family homes; FEMA's records give no cost for duplexes, small apartment buildings or other types. To test this building, use Click homes and type a cost.";
        }
      } else if (p.mode === 'ids') {
        sentence = picked ? 'Raised: the most damaged single-family home in its census tract.' : 'Not raised.';
      } else sentence = picked ? 'Raised: you chose this building.' : 'Not raised.';
      return { key, i, kind: 'elevation', color: picked ? PROTECTED : '#6b7783', title, sentence, why: whyText,
        facts: facts(t, i, man, { rank }), ex: explainBuilding(t, i, ctx, { raiseFt: p.raise }) };
    }
    if (p?.kind === 'seawall') {
      return { key, i, kind: 'none', color: '#6b7783', title, sentence: 'Not near this wall: it is outside the area the wall is tested on.', facts: facts(t, i, man), ex: explainBuilding(t, i, ctx, {}) };
    }
    return { key, i, kind: 'none', color: '#6b7783', title, sentence: 'Floods in at least one storm today.', facts: facts(t, i, man), ex: explainBuilding(t, i, ctx, {}) };
  }
  // One building at a time (compare removed, D-209), opened on the map next to the building (D-211).
  function showCard(key, i) {
    infoPopup.remove(); popup.remove();
    const c = store.tiles.get(key).cols;
    const at = [c.lon[i], c.lat[i]];
    cardPopup.setLngLat(at).setHTML(cardHtml(makeCard(key, i))).addTo(map);
    // keep the card in view: if the building sits under the side column or near an edge, slide the map a little
    const p = map.project(at);
    const w = map.getContainer().clientWidth; const h = map.getContainer().clientHeight;
    const left = mobile() ? 20 : 400;
    const top = mobile() ? ($('side').getBoundingClientRect().bottom + 20) : 40;
    if (p.x < left + 170 || p.x > w - 170 || p.y < top + 260 || p.y > h - 40) {
      const tx = Math.min(Math.max(p.x, left + 170), w - 170);
      const ty = Math.min(Math.max(p.y, top + 260), h - 40);
      map.panBy([p.x - tx, p.y - ty], { duration: 400 });
    }
  }

  function showDry(f, lngLat) {
    const c = dryStore.tiles.get(f.properties.dk).cols; const i = f.properties.i;
    const html = dryHtml({ res1: c.res1[i], sqft: c.sqft[i], residents: c.bldg_residents?.[i], gq: c.bldg_res_gq?.[i],
      flag: residentFlag(c, i, man), ground: c.ground[i] }, fmt);   // D-233, D-236
    popup.remove();
    infoPopup.setLngLat(lngLat).setHTML(html).addTo(map);
  }
  map.on('dblclick', (e) => { if (drawing && drawing.kind !== 'click') { e.preventDefault(); finishDrawing(); } });

  // drag a placed wall or area; results update while it moves
  let drag = null;
  let busy = false;
  let pending = false;
  async function dragCompute() {
    if (busy) { pending = true; return; }
    busy = true;
    do {
      pending = false;
      await update(projects[drag?.k ?? sel], { fromDrag: true });
    } while (pending && !removed);
    busy = false;
  }
  function startEndDrag(e) {
    if (drawing) return;
    const f = e.features?.[0];
    if (!f) return;
    e.preventDefault();
    const k = Number(f.properties.k);
    const p = projects[k];
    const other = Number(f.properties.end) === 0 ? p.line[p.line.length - 1] : p.line[0];
    drag = { k, end: true, other };
    map.dragPan.disable();
    map.getCanvas().style.cursor = 'grabbing';
  }
  function startDrag(e) {
    if (drawing || drag) return;
    if (map.queryRenderedFeatures(e.point, { layers: ['wi-ends'] }).length) return;   // an end handle takes it (D-232)
    const f = map.queryRenderedFeatures(e.point, { layers: ['wi-walls', 'wi-walls-ghost', 'wi-areas-fill'] })[0];
    if (!f) return;
    e.preventDefault();
    const k = Number(f.properties.k);
    const p = projects[k];
    sel = k;
    drag = { k, start: [e.lngLat.lng, e.lngLat.lat], orig: JSON.parse(JSON.stringify(p.kind === 'seawall' ? p.drawn : p.ring)) };
    map.dragPan.disable();
    map.getCanvas().style.cursor = 'grabbing';
  }
  function moveDrag(e) {
    if (!drag) return;
    if (drag.end) {
      // while an end moves: the handle and a straight preview; the wall is placed on the shoreline on drop (D-232)
      drag.at = [e.lngLat.lng, e.lngLat.lat];
      map.getSource('wi-ends').setData({ type: 'FeatureCollection', features: [
        { type: 'Feature', properties: { end: 0 }, geometry: { type: 'Point', coordinates: drag.other } },
        { type: 'Feature', properties: { end: 1 }, geometry: { type: 'Point', coordinates: drag.at } }] });
      map.getSource('wi-draft').setData({ type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [drag.other, drag.at] } }] });
      return;
    }
    const dx = e.lngLat.lng - drag.start[0]; const dy = e.lngLat.lat - drag.start[1];
    const moved = drag.orig.map(([lo, la]) => [lo + dx, la + dy]);
    const p = projects[drag.k];
    if (p.kind === 'seawall') { p.drawn = moved; p.onShore = false; } else p.ring = moved;
    drawProjects();
    dragCompute();
  }
  function endDrag() {
    if (!drag) return;
    const d = drag;
    drag = null;
    if (d.end) {
      map.getSource('wi-draft').setData(EMPTY);
      if (d.at) {
        const p = projects[d.k];
        Object.assign(p, { drawn: [d.other, d.at], endsMode: true, onShore: false });
        update(p);
      } else drawProjects();
    }
    map.dragPan.enable();
    map.getCanvas().style.cursor = '';
  }
  map.on('mousedown', 'wi-ends', startEndDrag);
  map.on('touchstart', 'wi-ends', (e) => { if (e.points.length === 1) startEndDrag(e); });
  map.on('mouseenter', 'wi-ends', () => { if (!drawing && !drag) map.getCanvas().style.cursor = 'grab'; });
  map.on('mouseleave', 'wi-ends', () => { if (!drawing && !drag) map.getCanvas().style.cursor = ''; });
  map.on('mousemove', 'wi-wall-low', (e) => {
    if (drag) return;
    popup.setLngLat(e.lngLat).setHTML('Ground here is higher than the wall top.').addTo(map);
  });
  map.on('mouseleave', 'wi-wall-low', () => popup.remove());
  map.on('mousedown', 'wi-walls', startDrag);
  map.on('mousedown', 'wi-walls-ghost', startDrag);
  map.on('mousedown', 'wi-areas-fill', startDrag);
  map.on('touchstart', 'wi-walls', (e) => { if (e.points.length === 1) startDrag(e); });
  map.on('touchstart', 'wi-areas-fill', (e) => { if (e.points.length === 1) startDrag(e); });
  map.on('mousemove', moveDrag);
  map.on('touchmove', moveDrag);
  map.on('mouseup', endDrag);
  map.on('touchend', endDrag);
  for (const l of ['wi-walls', 'wi-areas-fill']) {
    map.on('mouseenter', l, () => { if (!drawing && !drag) map.getCanvas().style.cursor = 'grab'; });
    map.on('mouseleave', l, () => { if (!drawing && !drag) map.getCanvas().style.cursor = ''; });
  }
  map.on('mousemove', 'wi-mpoints', (e) => {
    if (drag) return;
    popup.setLngLat(e.lngLat).setHTML(measuringPointText(e.features[0].properties)).addTo(map);
  });
  map.on('mouseleave', 'wi-mpoints', () => popup.remove());
  map.on('mousemove', 'wi-buildings', (e) => {
    if (drag || infoPopup.isOpen()) return;
    popup.setLngLat(e.lngLat).setHTML(`Flood damage today: about <b>${money(e.features[0].properties.eyd)}</b> a year<br><span style="color:#6b7783">click for details</span>`).addTo(map);
  });
  map.on('mouseleave', 'wi-buildings', () => popup.remove());
  // the 1 km squares (D-229): one line on hover; a building under the pointer wins while both are fading
  map.on('mousemove', 'wi-grid', (e) => {
    if (drag || drawing || infoPopup.isOpen() || gridPopup?.isOpen() || !grid) return;
    if (map.getZoom() >= FADE_ZOOM && map.queryRenderedFeatures(e.point, { layers: ['wi-buildings'] }).length) return;
    popup.setMaxWidth('none').setLngLat(e.lngLat).setHTML(`<span class="gline">${esc(hoverLine(grid.cells[e.features[0].properties.id], grid.few_min))}</span>`).addTo(map);
  });
  map.on('mouseleave', 'wi-grid', () => popup.remove().setMaxWidth('240px'));

  if (import.meta.env.DEV) {
    // for the timing check in the Part 2 report (drag measurement) and screenshots
    window.__whatIf = { map, projects, get tour() { return tour; }, get markers() { return markers; }, dragTimes, loadExamples: () => setTool('examples'), update, compute, showCard, setWhy, setTool, get sel() { return sel; }, get store() { return store; },
      add: (kind, extra) => update(newProject(kind, extra)) };
  }

  // ---------------------------------------------------------------- guided tour (D-215)
  const waitFor = async (ok, ms = 20000) => { const t0 = Date.now(); while (!ok() && Date.now() - t0 < ms && !removed) await new Promise((r) => setTimeout(r, 120)); };
  const openExamples = async () => {
    await waitFor(() => man && mapReady);
    if (tool !== 'examples') setTool('examples');
    await waitFor(() => projects.length && projects.every((p) => p.res) && !$('results').hidden);
  };
  // the tour's sample projects (demo: true) are ordinary projects while it runs and are removed when it ends
  const openTool = (t) => { if (tool !== t) setTool(t); };
  const fitTo = (pts) => {
    const lo = pts.map((q) => q[0]); const la = pts.map((q) => q[1]);
    map.fitBounds([[Math.min(...lo), Math.min(...la)], [Math.max(...lo), Math.max(...la)]], { padding: sidePad(), maxZoom: 15.5, duration: 0 });
  };
  const showDemo = (p) => { sel = projects.indexOf(p); drawProjects(); renderResults(); };
  async function demoWall() {
    await waitFor(() => man && mapReady);
    let p = projects.find((q) => q.demo && q.kind === 'seawall');
    if (!p) {
      const line = examples.find((e) => e.kind === 'seawall')?.line;
      if (!line) return;
      p = newProject('seawall', { demo: true, name: 'Sample seawall', drawn: line, crest: Number($('crest').value) });
      await update(p);
    }
    showDemo(p);
    fitTo(p.line);
  }
  async function demoArea() {
    await waitFor(() => man && mapReady);
    let p = projects.find((q) => q.demo && q.kind === 'elevation');
    if (!p) {
      const e = examples.find((x) => x.kind === 'elevation');
      if (!e) return;
      const probe = { kind: 'elevation', mode: 'ids', fd_ids: e.fd_ids, tiles: e.tiles, raise: 3 };
      await compute(probe);
      const b = probe.res?.perBuilding?.[0];
      if (!b) return;
      const d = 0.0025;   // about 250 m each way
      const ring = [[b.lon - d, b.lat - d], [b.lon + d, b.lat - d], [b.lon + d, b.lat + d], [b.lon - d, b.lat + d]];
      $('n-homes').value = '5';
      p = newProject('elevation', { demo: true, name: 'Sample raised homes', mode: 'area', ring, n: 5, raise: Number($('raise').value) });
      await update(p);
    }
    showDemo(p);
    fitTo(p.ring);
  }
  function removeDemos() {
    const keep = (list) => list.filter((p) => !p.demo);
    if (ownProjects) ownProjects = keep(ownProjects);
    const left = keep(projects);
    if (left.length === projects.length) return;
    projects.length = 0;
    projects.push(...left);
    sel = projects.length - 1;
    drawProjects();
    renderResults();
  }
  const tour = createTour({
    root,
    onEnd: () => { cardPopup.remove(); removeDemos(); $('tour-btn')?.focus({ preventScroll: true }); },
    steps: [
      { title: 'Welcome to Flood What-If',
        text: 'This tool estimates how much flood damage a project would prevent in Miami-Dade, and whether it is worth its cost. The tour takes about a minute, and you can leave it at any time.',
        before: async () => { cancelDrawing(); cardPopup.remove(); } },
      { title: 'Three tabs',
        text: '<b>Seawall</b>: draw a wall along the coast. <b>Raise homes</b>: lift homes above the flood. <b>Examples</b>: three ready-made projects. The tour opens Examples for you next.',
        target: () => root.querySelector('.bar .seg') },
      { title: 'The answer for one project',
        text: 'How much damage it prevents in an average year, how many buildings and residents it protects, and how many dollars come back for each dollar spent. <b>Pays back</b> means the benefits are larger than the cost.',
        before: async () => { await openExamples(); cardPopup.remove(); if (sel !== 0) { sel = 0; drawProjects(); renderResults(); } },
        target: () => $('results') },
      { title: 'Cost and details',
        text: 'The cost is a typical figure from FEMA grant records. Click the pencil to try your own number. <b>Details</b> shows how every number was worked out.',
        before: openExamples,
        target: () => $('cost-edit')?.closest('div') || $('results') },
      { title: 'Switch between projects',
        text: 'Each project has a number. Click a number here, or the matching circle on the map, to see that project.',
        before: openExamples,
        target: () => $('projects') },
      { title: 'What happens to one building',
        text: 'Green dots are buildings the project protects. Click any building to see its flood damage today, after the project, and why.',
        before: async () => {
          await openExamples();
          if (sel !== 0) { sel = 0; drawProjects(); renderResults(); }
          const p = projects[0];
          const q = p?.reasons?.find((r) => r.reason === 'protected');
          if (!q) return;
          const c = store.tiles.get(q.key).cols;
          map.jumpTo({ center: [c.lon[q.i], c.lat[q.i]], zoom: 16, padding: sidePad() });
          await new Promise((r) => { map.once('idle', r); setTimeout(r, 2500); });
          showCard(q.key, q.i);
        },
        target: () => root.querySelector('.cardpop') },
      { title: 'Show why',
        text: 'Turn this on to color every building by flood damage and see why some buildings near a wall are still not protected. <b>Show each building\'s nearest water</b> then draws a line to nearest water: a straight line from each building behind the wall to its closest open water. It is not the path water would take.',
        before: async () => { cardPopup.remove(); },
        target: () => $('legend') },
      { title: 'Add a seawall',
        text: 'Open the <b>Seawall</b> tab and click <b>Draw a wall</b>. Click points along the blue coast line, then double-click to finish. On the next step the tour draws one for you.',
        before: async () => { cardPopup.remove(); openTool('seawall'); },
        target: () => $('tool-seawall') },
      { title: 'Your seawall',
        text: 'The tour drew a wall on the Miami Beach coast, and its card is below. Drag <b>Top of the wall</b> (or pick a city rule height) and watch the damage prevented and the dollars back per $1 change at once.',
        before: async () => { openTool('seawall'); await demoWall(); },
        target: () => $('crest')?.closest('label') },
      { title: 'Raise homes',
        text: '<b>Draw an area</b>: click its corners, then double-click; the most damaged single-family homes inside are raised. <b>Homes to raise</b> sets how many. <b>Click homes</b> lets you pick buildings one by one. <b>Raise by</b> sets the height.',
        before: async () => { cardPopup.remove(); openTool('elevation'); if (emode !== 'area') { emode = 'area'; renderElevHelp(); } },
        target: () => $('tool-elevation') },
      { title: 'Your raised homes',
        text: 'The tour drew an area in Miami Shores and raised its 5 most damaged homes, shown in green on the map. Change <b>Homes to raise</b> or <b>Raise by</b> to see the effect.',
        before: async () => { openTool('elevation'); await demoArea(); },
        target: () => $('results') },
      { title: 'Where the numbers come from',
        text: '<b>About</b> explains the data, the method and the limits. All numbers are estimates for discussion, not for decisions. The sample projects go away when the tour ends. Reopen it any time with the <b>Tour</b> button.',
        target: () => $('about-btn') },
    ],
  });

  return () => {
    removed = true;
    panel.removeEventListener('click', onPanelClick);
    panel.removeEventListener('input', onPanelInput);
    panel.removeEventListener('change', onPanelChange);
    panel.removeEventListener('keydown', onPanelKey);
    root.removeEventListener('mouseover', onOver);
    root.removeEventListener('mouseout', onOut);
    root.removeEventListener('focusin', onOver);
    root.removeEventListener('focusout', hideTip);
    root.removeEventListener('click', onTap);
    popup.remove();
    infoPopup.remove();
    cardPopup.remove();
    tour.stop();
    for (const mk of markers) mk.remove();
    map.remove();
    if (import.meta.env.DEV) delete window.__whatIf;
  };
}
