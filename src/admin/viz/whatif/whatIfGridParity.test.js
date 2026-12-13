// @vitest-environment node
/**
 * Parity for the county summary grid (D-229): the browser rebuilds every 1 km square from the tiles it loads and
 * must match grid.json from Python (scripts/benefit/what_if_grid.py): flooding counts exactly, dollars and residents
 * within float rounding. The count of all buildings (the 100-year share's denominator) adds the dry buildings, whose
 * tiles keep only float32 lon/lat (about 1 m precision), so a dry building within about 1 m of a cell edge can land in
 * the next cell: allowed within 2 per cell (measured 2026-12-01: 92 of 1,401 cells differ by 1 or 2, county total by 1). Needs the private export (git-ignored, D-095); skipped where it is missing.
 */
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { gunzipSync } from 'node:zlib';
import { readTile } from './whatIfEngine.js';
import { cellsFromTiles, cellHtml, hoverLine } from './whatIfGrid.js';

const DIR = path.resolve(__dirname, '../../../../Modelling Data from Web/outputs/admin_data/what_if');
const HAVE = existsSync(path.join(DIR, 'grid.json')) && existsSync(path.join(DIR, 'manifest.json'));
const d = HAVE ? describe : describe.skip;

function readAll(list) {
  const m = new Map();
  for (const t of list) {
    const b = gunzipSync(readFileSync(path.join(DIR, t.file)));
    m.set(`${t.ix}_${t.iy}`, readTile(b.buffer.slice(b.byteOffset, b.byteOffset + b.length)));
  }
  return m;
}

d('What-If summary grid parity with Python (D-229)', () => {
  it('rebuilds every 1 km square from the tiles', () => {
    const man = JSON.parse(readFileSync(path.join(DIR, 'manifest.json'), 'utf8'));
    const grid = JSON.parse(readFileSync(path.join(DIR, 'grid.json'), 'utf8'));
    const js = new Map(cellsFromTiles(readAll(man.tiles), readAll(man.dry_tiles), grid.cell_m, grid.few_min).map((c) => [`${c.cx}_${c.cy}`, c]));
    const bad = []; const totB = [0, 0];
    for (const p of grid.cells) {
      const b = js.get(`${p.cx}_${p.cy}`);
      if (!b) { bad.push(`${p.cx}_${p.cy} missing`); continue; }
      for (const k of ['flood_b', 'flood_r', 'b100', 'few', 'dry', 'no_ground']) if (b[k] !== p[k]) bad.push(`${p.cx}_${p.cy} ${k} ${b[k]} vs ${p[k]}`);
      if (Math.abs(b.buildings - p.buildings) > 2) bad.push(`${p.cx}_${p.cy} buildings ${b.buildings} vs ${p.buildings}`);
      totB[0] += b.buildings; totB[1] += p.buildings;
      for (const k of ['eyd_low', 'eyd_mid', 'eyd_high', 'residents']) {
        if (Math.abs(b[k] - p[k]) > Math.max(1, 1e-5 * p[k])) bad.push(`${p.cx}_${p.cy} ${k} ${b[k]} vs ${p[k]}`);
      }
    }
    expect(js.size).toBe(grid.cells.length);
    expect(bad.slice(0, 10)).toEqual([]);
    expect(Math.abs(totB[0] - totB[1])).toBeLessThanOrEqual(5);
    expect(grid.cells.reduce((a, c) => a + c.flood_b, 0)).toBe(348094);   // D-218 countywide flooding buildings
  });
});

// needs no private data, so it runs on every checkout
describe('What-If summary grid labels (D-229)', () => {
  it('never shows numbers for a few-building cell, and hides counts of 1 to 9', () => {
    const few = { few: 1, eyd_mid: 5e5, flood_b: 3, residents: 7 };
    expect(hoverLine(few, 10)).not.toMatch(/\d/);
    expect(cellHtml(few, 10)).not.toMatch(/\$/);
    const c = { few: 0, eyd_mid: 1.2e6, eyd_low: 5e5, eyd_high: 3e6, flood_b: 340, buildings: 500, residents: 4, b100: 6 };
    expect(hoverLine(c, 10)).toBe('$1.2M a year · 340 flooding buildings · fewer than 10 residents');
    expect(cellHtml(c, 10)).toContain('fewer than 10 buildings');
  });

  it('labels squares with buildings but no flooding (D-231)', () => {
    expect(hoverLine({ dry: 1, few: 0, buildings: 640 }, 10)).toBe('No flooding in modelled storms · 640 buildings');
    expect(hoverLine({ dry: 1, few: 0, buildings: 3 }, 10)).toBe('No flooding in modelled storms · fewer than 10 buildings');
    expect(cellHtml({ dry: 1, few: 0, buildings: 640 }, 10)).toContain('C-8 and C-9');
  });

  it('labels a square whose buildings all have no ground height as not modelled (D-233)', () => {
    const t = "Not modelled: no ground height here (over water or no elevation data), so we can't tell if it floods.";
    expect(hoverLine({ dry: 1, few: 0, buildings: 1, no_ground: 1 }, 10)).toBe(t);
    expect(cellHtml({ dry: 1, few: 0, buildings: 1, no_ground: 1 }, 10)).toContain(t);
    expect(hoverLine({ dry: 1, few: 0, buildings: 5, no_ground: 1 }, 10)).toBe('No flooding in modelled storms · fewer than 10 buildings');
  });
});
