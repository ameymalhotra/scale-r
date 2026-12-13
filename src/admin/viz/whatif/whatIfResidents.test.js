// @vitest-environment node
// D-236: residents from 2020 Census blocks. Residents protected counts each physical building once, uses only
// spatially allocated residents, and keeps "no estimate" apart from 0 (never falls back to NSI).
import { elevate, makeContext } from './whatIfEngine.js';
import { POST2020_NOTE, UNAVAILABLE_TEXT, cardHtml, cardMoney, dryHtml, nsiIdsHtml, residentFlag, residentsText, residentsValue } from './whatIfExplain.js';

const FLAGS = ['zero_not_residential', 'allocated', 'allocated_incl_gq_fallback', 'zero_built_after_2020',
  'zero_block_no_population', 'zero_block_population_elsewhere', 'unavailable_no_weight', 'unavailable_no_block'];
const curve = { x: [-10, 0, 10], mean: [0, 0.2, 0.6], low: [0, 0.1, 0.5], high: [0, 0.3, 0.7] };
const curves = { 'RES3|structure|fresh': curve, 'RES3|contents|fresh': curve, 'COM1|structure|fresh': curve, 'COM1|contents|fresh': curve };
const man = {
  events: [{ name: 'p10', annual_chance: 0.1 }, { name: 'p04', annual_chance: 0.04 }, { name: 'p02', annual_chance: 0.02 },
    { name: 'p01', annual_chance: 0.01 }, { name: 'p002', annual_chance: 0.002 }],
  range: { ffe_shift_estimated_ft: { low: 1, high: -1 } },
  lists: { occtype: ['COM1', 'RES3'], found_type: ['S'] },
  population: { flags: FLAGS },
};
const ctx = makeContext(man, curves);
const F = (a) => Float32Array.from(a);

/** Records 0 and 1: one mixed-use building (same point; flats over a shop, 30.4 residents on the flats record);
 * record 2: a building with no estimate; record 3: a post-2020 building (0). Every record floods by 2 ft. */
function tile({ withBldg = true } = {}) {
  const n = 4;
  const lv = F([6, 6, 6, 6]);
  const cols = {
    x: F([10, 10, 50, 90]), y: F([10, 10, 50, 90]), ground: F([3, 3, 3, 3]), ffe: F([4, 4, 4, 4]), ffe_est: new Uint8Array(n),
    occ: Uint8Array.from([1, 0, 1, 1]), found: new Uint8Array(n), stories: Uint8Array.from([3, 3, 1, 1]), flags: new Uint8Array(n),
    val_struct: F([1e6, 2e5, 3e5, 3e5]), val_cont: F([5e5, 1e5, 1e5, 1e5]), jv: F([0, 0, 0, 0]), segment: new Uint8Array(n),
    residents: F([30.4, 0, NaN, 0]), res_flag: Uint8Array.from([1, 1, 7, 3]),
  };
  if (withBldg) { cols.bldg_residents = F([30.4, 30.4, NaN, 0]); cols.bldg_res_gq = F([0, 0, NaN, 0]); }
  for (const e of man.events) { cols[`wc_${e.name}`] = lv; cols[`wo_${e.name}`] = F([NaN, NaN, NaN, NaN]); }
  return { n, cols, origin: [0, 0] };
}
const picks = [0, 1, 2, 3].map((i) => ({ key: 't', i }));

describe('residents protected (D-236)', () => {
  it('counts a mixed-use building once, with its whole population', () => {
    const r = elevate(new Map([['t', tile()]]), picks.slice(0, 2), 4, ctx);
    expect(r.buildingsProtected).toBe(1);
    expect(r.recordsProtected).toBe(2);
    expect(r.residentsProtected).toBeCloseTo(30.4, 4);
  });
  it('keeps buildings without an estimate apart, and adds 0 for a post-2020 building', () => {
    const r = elevate(new Map([['t', tile()]]), picks, 4, ctx);
    expect(r.buildingsProtected).toBe(3);
    expect(r.residentsProtected).toBeCloseTo(30.4, 4);
    expect(r.residentsUnavailable).toBe(1);
  });
  it('never falls back to another population when the tile has no 2020 column', () => {
    const r = elevate(new Map([['t', tile({ withBldg: false })]]), picks, 4, ctx);
    expect(r.residentsProtected).toBe(0);
    expect(r.residentsUnavailable).toBe(3);
  });
  it('does not round before the end', () => {
    const t = tile();
    t.cols.bldg_residents = F([0.4, 0.4, 0.4, 0.4]);
    t.cols.x = F([1, 2, 3, 4]);
    const r = elevate(new Map([['t', t]]), picks, 4, ctx);
    expect(r.residentsProtected).toBeCloseTo(1.6, 5);
  });
});

describe('resident wording (D-236)', () => {
  it('separates 0, post-2020 and unavailable', () => {
    expect(residentsText(0, 0, 'zero_not_residential')).toBe('0');
    expect(residentsText(0, 0, 'zero_built_after_2020')).toBe(`0 (${POST2020_NOTE})`);
    expect(POST2020_NOTE).toBe('Constructed after 2020; not represented in the 2020 Census population baseline.');
    expect(residentsText(NaN, NaN, 'unavailable_no_block')).toBe(UNAVAILABLE_TEXT);
    expect(residentsText(3, 0, null)).toBe(UNAVAILABLE_TEXT);
  });
  it('rounds only for display and shows group quarters', () => {
    expect(residentsValue(2.347)).toBe('2.3');
    expect(residentsValue(1858.4)).toBe('1,858');
    expect(residentsText(120.2, 100.1, 'allocated')).toBe('120 (incl. 100 in group quarters)');
  });
  it('reads the flag from the manifest list', () => {
    const t = tile();
    expect(residentFlag(t.cols, 3, man)).toBe('zero_built_after_2020');
    expect(residentFlag({}, 0, man)).toBe(null);
  });
  it('dry popup uses the 2020 wording', () => {
    const fmt = (n) => Math.round(n).toLocaleString('en-US');
    expect(dryHtml({ res1: 1, sqft: 0, residents: 2.35, gq: 0, flag: 'allocated', ground: 7.5 }, fmt))
      .toBe('<b>Stays dry in all five storms</b><br>Single-family home<br>Estimated residents (2020 Census): 2.4');
    expect(dryHtml({ res1: 0, sqft: 0, residents: NaN, gq: NaN, flag: 'unavailable_no_block', ground: 7.5 }, fmt)).toContain(UNAVAILABLE_TEXT);
  });
});

describe('NSI IDs of a building with several uses', () => {
  const uses = [{ label: 'Apartments', code: 'RES3C', id: 100117553 }, { label: 'Shop', code: 'COM1', id: 100117554 }];
  it('lists every use with its NSI record ID, collapsed by default', () => {
    const h = nsiIdsHtml(uses);
    expect(h).toContain('<details class="more ids"><summary>NSI IDs (2)</summary>');
    expect(h).not.toContain('<details class="more ids" open');
    expect(h).toContain('<td>100117553</td>');
    expect(h).toContain('<td>100117554</td>');
    expect(h).toContain('RES3C');
  });
  it('shows nothing without ids', () => {
    expect(nsiIdsHtml([{ label: 'Shop', code: 'COM1' }])).toBe('');
    expect(nsiIdsHtml(undefined)).toBe('');
  });
});

describe('money on a building card', () => {
  it('rounds small figures to the dollar, the same way for the total and each use', () => {
    expect(cardMoney(5.36)).toBe('$5');
    expect(cardMoney(0)).toBe('$0');
    expect(cardMoney(0.3)).toBe('under $1');
    expect(cardMoney(999.6)).toBe('$1.0k');
    expect(cardMoney(1566)).toBe('$1.6k');
    expect(cardMoney(-12.4)).toBe('-$12');
    expect(cardMoney(NaN)).toBe('n/a');
  });
  it('a building whose only damage is $5.36 a year shows $5 on top and in its uses', () => {
    const ex = { storms: [], eydBefore: 0, eydAfter: 0 };
    const uses = [{ label: 'Place of worship', code: 'REL1', id: 1, before: 0, after: 0 },
      { label: 'Hotel or motel', code: 'RES4', id: 2, before: 5.36, after: 5.36 }];
    const h = cardHtml({ title: 'Building with 2 uses', kind: 'none', facts: [], ex, uses, total: { before: 5.36, after: 5.36 } });
    expect(h).toContain('<span class="n">$5</span><span class="l">flood damage a year today</span>');
    expect(h).toContain('<td>$5</td>');
    expect(h).not.toContain('$10');
  });
});
