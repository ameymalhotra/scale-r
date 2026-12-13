/**
 * County summary grid for the Flood What-If map (D-229): 1 km squares on the UTM 17N grid, shown before the
 * buildings appear. The numbers come from grid.json (scripts/benefit/what_if_grid.py); cellsFromTiles rebuilds the
 * same cells from the tiles so the parity test can check them against Python.
 * Small counts (CDC WONDER rule: statistics for fewer than ten, 0 to 9, are suppressed): a cell with fewer than
 * `few_min` flooding buildings shows no colour and no numbers; in other cells, residents and the 100-year count are
 * shown as "fewer than 10" when they are 1 to 9 (the 100-year share is then hidden too, so it cannot be worked back).
 * Squares with buildings but no flooding in any modelled storm are drawn in a light neutral colour (D-231), so areas
 * with no flooding do not look like missing data.
 */
import { NO_GROUND_TEXT, moneyShort, noGround } from './whatIfExplain.js';
import { toUtm17 } from './whatIfEngine.js';

export const GRID_LEGEND = 'Each square summarises the buildings inside it: average yearly flood damage today.';
export const GRID_COLORS = ['#fee8c8', '#fdbb84', '#fc8d59', '#d7301f', '#7f0000'];
export const FEW_COLOR = '#c9ced3';
export const DRY_COLOR = '#f8f7f4';   // near-white neutral with a beige outline (DRY_LINE): distinct from the cool grey "few" and the peach lowest class
export const DRY_LINE = '#c4bcab';
export const DRY_LABEL = 'No flooding in modelled storms';
export const RAIN_NOTE = "Rain flooding is only modelled in the C-8 and C-9 basins; elsewhere only coastal storm flooding and FEMA's mapped 100-year flood levels are shown.";

const n0 = (v) => Math.round(v).toLocaleString('en-US');
const small = (v, min) => v > 0 && v < min;

/** Mapbox fill colour: quintile classes from grid.json, few-building cells grey (outline only). */
export function gridColor(breaks) {
  const steps = breaks.flatMap((b, k) => [b, GRID_COLORS[k + 1]]);
  return ['case', ['==', ['get', 'dry'], 1], DRY_COLOR, ['==', ['get', 'few'], 1], FEW_COLOR,
    ['step', ['get', 'eyd_mid'], GRID_COLORS[0], ...steps]];
}

/** Legend classes: "Under $31k", "$31k to $150k", ..., "$780k or more". */
export function gridClasses(breaks) {
  const m = (v) => moneyShort(v);
  return GRID_COLORS.map((c, k) => ({
    color: c,
    label: k === 0 ? `Under ${m(breaks[0])}` : k === breaks.length ? `${m(breaks[k - 1])} or more` : `${m(breaks[k - 1])} to ${m(breaks[k])}`,
  }));
}

export function gridGeo(grid) {
  return {
    type: 'FeatureCollection',
    features: grid.cells.map((c, id) => ({
      type: 'Feature', id, properties: { id, few: c.few, dry: c.dry ? 1 : 0, eyd_mid: c.eyd_mid },
      geometry: { type: 'Polygon', coordinates: [[...c.sq, c.sq[0]]] },
    })),
  };
}

const countText = (v, min, one, many) => (small(v, min) ? `fewer than 10 ${many}` : `${n0(v)} ${Math.round(v) === 1 ? one : many}`);

/** Hover: "$1.2M a year · 340 flooding buildings · 900 residents". */
const allNoGround = (c) => c.no_ground > 0 && c.no_ground === c.buildings;   // every building has no ground height (D-233)

export function hoverLine(c, min) {
  if (c.dry && allNoGround(c)) return NO_GROUND_TEXT;
  if (c.dry) return `${DRY_LABEL} · ${countText(c.buildings, min, 'building', 'buildings')}`;
  if (c.few) return 'Few buildings: not shown, so single buildings cannot be identified';
  return `${moneyShort(c.eyd_mid)} a year · ${countText(c.flood_b, min, 'flooding building', 'flooding buildings')} · ${countText(c.residents, min, 'resident', 'residents')}`;
}

/** Click: the full numbers for one square. */
export function cellHtml(c, min) {
  if (c.dry && allNoGround(c)) return `<div class="gcell"><b>${NO_GROUND_TEXT}</b></div>`;
  if (c.dry) {
    return `<div class="gcell"><b>${DRY_LABEL}</b><p>${countText(c.buildings, min, 'building', 'buildings')} here; none has water above the ground in any of the five storms (10 to 500-year).</p>
      <p class="muted">${RAIN_NOTE}</p></div>`;
  }
  if (c.few) {
    return `<div class="gcell"><b>Few buildings</b><p>Fewer than ${min} buildings here flood in any storm, so the numbers are not shown and single buildings cannot be identified.</p></div>`;
  }
  const share100 = small(c.b100, min) ? 'fewer than 10 buildings' : `${Math.round((100 * c.b100) / c.buildings)}% (${n0(c.b100)} of ${n0(c.buildings)})`;
  const rows = [
    ['Yearly flood damage today', `<b>${moneyShort(c.eyd_mid)}</b> (range ${moneyShort(c.eyd_low)} to ${moneyShort(c.eyd_high)})`],
    ['Flooding buildings', `${n0(c.flood_b)} of ${n0(c.buildings)}`],
    ['Damage per flooding building', `${moneyShort(c.eyd_mid / c.flood_b)} a year`],
    ['Residents in flooding buildings', small(c.residents, min) ? 'fewer than 10' : n0(c.residents)],
    ['Flood in the 100-year storm', share100],
  ];
  return `<div class="gcell"><div class="gcell-h">1 km square</div><table>${rows.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join('')}</table>
    <p class="muted">Flooding: water above the ground in at least one of the five storms (10 to 500-year). Range: low and high damage cases.</p></div>`;
}

const cellKey = (cx, cy) => `${cx}_${cy}`;

/**
 * Rebuild the cells from the tiles, for the parity test. tiles: Map key -> readTile() result (flooding records);
 * dryTiles: the same for the dry records (lon/lat only). One building per NSI point (D-218).
 */
export function cellsFromTiles(tiles, dryTiles, cellM, few) {
  const out = new Map();
  const get = (cx, cy) => {
    const k = cellKey(cx, cy);
    if (!out.has(k)) out.set(k, { cx, cy, bset: new Set(), fset: new Set(), b100set: new Set(), ngset: new Set(), flood_r: 0, residents: 0, eyd_low: 0, eyd_mid: 0, eyd_high: 0 });
    return out.get(k);
  };
  for (const t of tiles.values()) {
    const c = t.cols; const [x0, y0] = t.origin;
    for (let i = 0; i < t.n; i += 1) {
      const cx = Math.floor((x0 + c.x[i]) / cellM); const cy = Math.floor((y0 + c.y[i]) / cellM);
      const r = get(cx, cy); const b = `${x0}|${y0}|${c.x[i]}|${c.y[i]}`;
      r.bset.add(b); r.fset.add(b);
      const w = Math.max(Number.isNaN(c.wc_p01[i]) ? -Infinity : c.wc_p01[i], Number.isNaN(c.wo_p01[i]) ? -Infinity : c.wo_p01[i]);
      if (w > c.ground[i]) r.b100set.add(b);
      r.flood_r += 1; if (Number.isFinite(c.residents[i])) r.residents += c.residents[i];   // carrier record holds the building (D-236)
      r.eyd_low += c.eyd_low[i]; r.eyd_mid += c.eyd_mid[i]; r.eyd_high += c.eyd_high[i];
    }
  }
  for (const t of dryTiles.values()) {
    const c = t.cols;
    for (let i = 0; i < t.n; i += 1) {
      const [x, y] = toUtm17(c.lon[i], c.lat[i]);
      const r = get(Math.floor(x / cellM), Math.floor(y / cellM)); const b = `d|${c.lon[i]}|${c.lat[i]}`;
      r.bset.add(b);   // squares with only dry buildings too (D-231)
      if (noGround(c.ground[i])) r.ngset.add(b);   // D-233
    }
  }
  return [...out.values()].map((r) => ({
    cx: r.cx, cy: r.cy, buildings: r.bset.size, no_ground: r.ngset.size, flood_b: r.fset.size, flood_r: r.flood_r, b100: r.b100set.size,
    residents: r.residents, eyd_low: r.eyd_low, eyd_mid: r.eyd_mid, eyd_high: r.eyd_high,
    few: r.fset.size > 0 && r.fset.size < few ? 1 : 0, dry: r.fset.size === 0 ? 1 : 0,
  }));
}
