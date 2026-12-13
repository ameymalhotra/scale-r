// @vitest-environment node
import { describe, expect, it } from 'vitest';
import {
  BELOW, DEFAULT_HEIGHT_M, HINT_3D, LAYER_3D, PITCH_3D, ZOOM_3D, beforeLayer, button3d, dotStroke, layer3d, metres, paint3d, streetsSourceId, view3d,
} from './whatIf3d.js';

// Evaluates the small subset of Mapbox expressions metres() builds, against one feature's properties.
function evaluate(expr, props) {
  if (!Array.isArray(expr)) return expr;
  const [op, ...a] = expr;
  const ev = (x) => evaluate(x, props);
  switch (op) {
    case 'get': return props[a[0]] ?? null;
    case 'has': return a[0] in props;
    case 'to-number': { const v = Number(ev(a[0])); return ev(a[0]) == null || Number.isNaN(v) ? ev(a[1]) : v; }
    case '>': return ev(a[0]) > ev(a[1]);
    case 'all': return a.every((x) => ev(x));
    case 'case': return ev(a[0]) ? ev(a[1]) : ev(a[2]);
    default: throw new Error(`not handled: ${op}`);
  }
}

describe('what-if 3D buildings (D-235)', () => {
  it('finds the Mapbox Streets source in the light style, and nothing in a style without it', () => {
    const style = { sources: {
      'wi-buildings': { type: 'geojson' },
      composite: { type: 'vector', url: 'mapbox://mapbox.mapbox-streets-v8,mapbox.mapbox-terrain-v2,mapbox.mapbox-bathymetry-v2' },
    } };
    expect(streetsSourceId(style)).toBe('composite');
    expect(streetsSourceId({ sources: { s: { type: 'vector', url: 'mapbox://mapbox.mapbox-streets-v80' } } })).toBeNull();
    expect(streetsSourceId({})).toBeNull();
    expect(streetsSourceId(null)).toBeNull();
  });

  it('uses the height in metres, and one storey when there is none', () => {
    const h = paint3d(false)['fill-extrusion-height'];
    expect(evaluate(h, { height: 120 })).toBe(120);
    expect(evaluate(h, { height: '8.5' })).toBe(8.5);
    expect(evaluate(h, {})).toBe(DEFAULT_HEIGHT_M);
    expect(evaluate(h, { height: 0 })).toBe(DEFAULT_HEIGHT_M);
    expect(DEFAULT_HEIGHT_M).toBe(3);
    const base = paint3d(false)['fill-extrusion-base'];
    expect(evaluate(base, {})).toBe(0);
    expect(evaluate(base, { min_height: 12 })).toBe(12);
    expect(evaluate(metres('x', 7), { x: 'n/a' })).toBe(7);
  });

  it('is neutral and see-through on both base maps', () => {
    for (const sat of [false, true]) {
      const p = paint3d(sat);
      expect(p['fill-extrusion-opacity']).toBeGreaterThan(0.3);
      expect(p['fill-extrusion-opacity']).toBeLessThan(0.8);
      const hex = p['fill-extrusion-color'].slice(1);
      const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
      expect(Math.max(r, g, b) - Math.min(r, g, b)).toBeLessThan(24);   // grey, not a damage colour
    }
  });

  it('outlines the dots only while 3D is on; off gives back exactly the satellite switch values (D-226)', () => {
    expect(dotStroke(false, false)).toEqual({ width: 0, color: '#ffffff' });
    expect(dotStroke(false, true)).toEqual({ width: 0.6, color: '#ffffff' });
    expect(dotStroke(true, false)).toEqual({ width: 1, color: '#4b5563' });
    expect(dotStroke(true, true)).toEqual({ width: 1, color: '#ffffff' });
  });

  it('builds a fill-extrusion layer from zoom 14 on the building source layer', () => {
    const l = layer3d('composite', false);
    expect(l).toMatchObject({ id: LAYER_3D, type: 'fill-extrusion', source: 'composite', 'source-layer': 'building', minzoom: ZOOM_3D });
    expect(ZOOM_3D).toBe(14);
    expect(JSON.stringify(l.filter)).toContain('extrude');
  });

  it('goes below the first model layer, so dots, markers, walls and drafts stay on top', () => {
    expect(BELOW[0]).toBe('wi-dry');
    expect(beforeLayer((id) => ['wi-dry', 'wi-buildings'].includes(id))).toBe('wi-dry');
    expect(beforeLayer((id) => id === 'wi-buildings')).toBe('wi-buildings');
    expect(beforeLayer(() => false)).toBeUndefined();
  });

  it('tilts when on and returns flat and north up when off', () => {
    expect(view3d(true)).toEqual({ pitch: PITCH_3D });
    expect(PITCH_3D).toBe(55);
    expect(view3d(false)).toEqual({ pitch: 0, bearing: 0 });
  });

  it('labels the switch and shows the zoom hint only when on below zoom 14', () => {
    expect(button3d(false, 10)).toEqual({ label: 'Show 3D buildings', title: 'Show 3D buildings', pressed: 'false', hint: false });
    expect(button3d(true, 13.9)).toEqual({ label: 'Hide 3D buildings', title: HINT_3D, pressed: 'true', hint: true });
    expect(button3d(true, 14)).toEqual({ label: 'Hide 3D buildings', title: 'Hide 3D buildings', pressed: 'true', hint: false });
  });
});
