// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { NO_GROUND_TEXT, dryHtml, groundChip, heightHtml, moneyShort, noGround, shortSentence, stormList } from './whatIfExplain.js';

// Plain wording on the main screen (D-208): rounded dollars and one-line answers.
describe('what-if wording', () => {
  it('rounds money for the main screen', () => {
    expect(moneyShort(1264512)).toBe('$1.3M');
    expect(moneyShort(12345678)).toBe('$12M');
    expect(moneyShort(12231)).toBe('$12k');
    expect(moneyShort(8585)).toBe('$8.6k');
    expect(moneyShort(854)).toBe('$850');
    expect(moneyShort(-8007)).toBe('-$8.0k');
    expect(moneyShort(NaN)).toBe('n/a');
  });

  it('lists storms in plain words', () => {
    expect(stormList(['p10', 'p04', 'p02'])).toBe('the 10, 25 and 50-year storms');
    expect(stormList(['p01'])).toBe('the 100-year storm');
    expect(stormList([])).toBe('');
  });

  it('gives a one-line answer for each reason', () => {
    const storm = (ev, wet, blocked) => ({ ev, wet, blocked });
    const ex = { storms: [storm('p10', false, true), storm('p04', true, true), storm('p02', true, true), storm('p01', true, false), storm('p002', true, false)] };
    expect(shortSentence('protected', null, ex)).toBe('Protected: the wall blocks the 25 and 50-year storms here.');
    expect(shortSentence('inner_water', { name: 'Indian Creek' }, ex)).toBe('Not protected: water reaches it through Indian Creek.');
    expect(shortSentence('overtopped', null, ex)).toMatch(/^Not protected/);
    expect(shortSentence('rain_only', null, ex)).toMatch(/cannot help/);
  });
});

// Seawall height on the card (D-232)
describe('seawall height wording', () => {
  const base = { how: 'between_wall_ends', points: 62, skipped: 0, heightMedian: 7.6, heightP10: 6.51, heightP90: 11.8, heightMin: -3.62, heightMax: 11.8 };
  it('gives the typical height, the 10th to 90th range and the share above and below the ground', () => {
    const h = heightHtml({ ...base, shareBelow: 1 / 62, shareAbove: 61 / 62 });
    expect(h).toContain('Top is 7.6 ft above the ground (typical); 6.5 to 11.8 ft above along most of the wall');
    expect(h).toContain('Above the ground along 98% of the wall; below the ground along 2% (ground there is already higher than the top, so the wall adds nothing there).');
    expect(h).toContain('Lowest to highest along the wall: 3.6 ft below to 11.8 ft above');   // min and max on hover only
  });
  it('says so when the top is above the ground everywhere, and counts skipped points', () => {
    const h = heightHtml({ ...base, heightMin: 4.3, shareBelow: 0, shareAbove: 1, skipped: 10 });
    expect(h).toContain('Above the ground along the whole wall.');
    expect(h).toContain('10 points skipped: no clear land within 100 m of the shoreline there.');
  });
  it('reads a top below the ground with positive distances', () => {
    const h = heightHtml({ ...base, heightMedian: -1.5, heightP10: -2.5, heightP90: -0.5, heightMin: -3, heightMax: -0.2, shareBelow: 1, shareAbove: 0 });
    expect(h).toContain('Top is 1.5 ft below the ground (typical); 0.5 to 2.5 ft below along most of the wall');
    expect(h).toContain('Below the ground along the whole wall');
    expect(h).not.toMatch(/-\d/);
  });
  it('shows nothing without measuring points', () => {
    expect(heightHtml({ how: 'none', points: 0 })).toBe('');
  });
});

// One rule preset (D-232): the county's 6.0 ft minimum, with the stricter-local-rule note on hover
describe('seawall top preset', () => {
  it('has one button, 6.0 ft, with the county rule tooltip', async () => {
    const { readFileSync } = await import('node:fs');
    const html = readFileSync(new URL('./whatIfMap.html', import.meta.url), 'utf8');
    const buttons = html.match(/data-top="[^"]+"/g);
    expect(buttons).toEqual(['data-top="6"']);
    expect(html).toContain('6.0 ft · Miami-Dade County minimum');
    expect(html).toContain("Miami Beach's own rule is 5.7 ft, so the county's 6 ft governs there.");
    expect(html).not.toContain('5.7 ft · Miami Beach');
  });
});

// D-233: a dry-tile building with no ground height is labelled not modelled, with the reason.
describe('buildings with no ground height', () => {
  const fmt = (v) => String(Math.round(v));
  it('flags blank ground only', () => {
    expect(noGround(NaN)).toBe(true);
    expect(noGround(undefined)).toBe(true);
    expect(noGround(0)).toBe(false);
    expect(noGround(-1.6)).toBe(false);
  });
  it('says not modelled and why, never "stays dry"', () => {
    const h = dryHtml({ res1: 0, sqft: 1282, residents: 0, ground: NaN }, fmt);
    expect(h).toContain("Not modelled: no ground height here (over water or no elevation data), so we can't tell if it floods.");
    expect(h).toContain(NO_GROUND_TEXT);
    expect(h).not.toContain('Stays dry');
  });
  it('keeps the dry wording when there is a ground', () => {
    expect(dryHtml({ res1: 1, sqft: 0, residents: 3, gq: 0, flag: 'allocated', ground: 7.5 }, fmt)).toBe('<b>Stays dry in all five storms</b><br>Single-family home<br>Estimated residents (2020 Census): 3');
  });
});

// D-234: a wall whose own measuring points were all skipped says so
describe('wall with no usable measuring points', () => {
  it('says the points were skipped when none within 500 m has a value', () => {
    const c = groundChip({ how: 'none', points: 0, skipped: 7 });
    expect(c.short).toBe('Ground height not known here');
    expect(c.full).toContain('All 7 measuring points along this wall were skipped');
    expect(c.full).toContain('no point within 500 m has a ground height');
  });
  it('keeps the old wording when the wall has no points at all', () => {
    expect(groundChip({ how: 'none', points: 0, skipped: 0 }).full).toContain('No measuring point within 500 m of this wall.');
  });
  it('names the skipped points when the nearest point is used, and the card counts them', () => {
    const g = { how: 'nearest_point', points: 1, skipped: 8, groundMedian: 1.17, heightMedian: 4.83 };
    expect(groundChip(g).full).toContain("All 8 measuring points between the wall's ends were skipped");
    expect(groundChip(g).full).toContain('1.2 ft NAVD88');
    expect(heightHtml(g)).toContain('8 points skipped');
    expect(groundChip({ how: 'between_wall_ends' })).toBeNull();
  });
});

describe('measuring point hover (PR #15 review)', () => {
  it('shows the ground height of a measured point', async () => {
    const { measuringPointText } = await import('./whatIfExplain.js');
    expect(measuringPointText({ g: 3.24, skipped: false })).toBe('Measuring point: ground <b>3.2 ft</b> NAVD88');
    expect(measuringPointText({ g: 0, skipped: false })).toBe('Measuring point: ground <b>0.0 ft</b> NAVD88');
  });
  it('says a skipped point was skipped instead of showing 0 or NaN', async () => {
    const { measuringPointText } = await import('./whatIfExplain.js');
    for (const p of [{ g: -999, skipped: true }, { g: -999, skipped: 'true' }, { g: null }, {}]) {
      expect(measuringPointText(p)).toMatch(/^Measuring point skipped: no clear land within 100 m/);
    }
  });
});
