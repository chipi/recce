import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import {
  answered, clicked, escaping, firstToMark, frameSize, guideShows, handMark, inCrop, markOn, marksCount, mayChange, nudge, nudged, removalKey, saveable, oneIsOff, qualityLines, step, stored, toImage, toView, ZOOM, zoomCrop,
  type Mark, type Offered, type PointView
} from '../src/lib/marking.ts';

const size = { width: 4000, height: 3000 };
const box = (w: number, h: number) => ({ left: 37.5, top: 112, width: w * ZOOM, height: h * ZOOM });
const near = (got: number[], want: number[]) => got.forEach((v, i) => assert.ok(Math.abs(v - want[i]) < 1e-9, `${got} is not ${want}`));

test('the crop is about the point, on whole pixels, inside the photograph', () => {
  assert.deepEqual(zoomCrop([2000.4, 1500.6], size), { x: 1744, y: 1245, w: 512, h: 512 });
  assert.deepEqual(zoomCrop([0, 0], size), { x: 0, y: 0, w: 512, h: 512 });
  assert.deepEqual(zoomCrop([4000, 0], size), { x: 3488, y: 0, w: 512, h: 512 });
  assert.deepEqual(zoomCrop([0, 3000], size), { x: 0, y: 2488, w: 512, h: 512 });
  assert.deepEqual(zoomCrop([4000, 3000], size), { x: 3488, y: 2488, w: 512, h: 512 });
  // A photograph smaller than the crop is the crop.
  assert.deepEqual(zoomCrop([10, 10], { width: 300, height: 200 }), { x: 0, y: 0, w: 300, h: 200 });
});

test('screen to image and back, at every corner of a crop at every corner of the photograph', () => {
  for (const s of [size, { width: 3000, height: 4000 }]) {
    for (const centre of [[0, 0], [s.width, 0], [0, s.height], [s.width, s.height], [1234.5, 987.25]] as [number, number][]) {
      const crop = zoomCrop(centre, s);
      const b = box(crop.w, crop.h);
      for (const p of [[crop.x, crop.y], [crop.x + crop.w, crop.y], [crop.x, crop.y + crop.h], [crop.x + crop.w, crop.y + crop.h], [crop.x + 0.5, crop.y + 0.5], [crop.x + 100.25, crop.y + 7.75]] as [number, number][]) {
        const [vx, vy] = toView(p, b, crop);
        near(toImage(b.left + vx, b.top + vy, b, crop), p);
      }
    }
  }
});

test('the first pixel’s centre is 0.5, 0.5, and one image pixel is four CSS pixels', () => {
  const crop = zoomCrop([0, 0], size);
  const b = box(crop.w, crop.h);
  near(toImage(b.left + ZOOM / 2, b.top + ZOOM / 2, b, crop), [0.5, 0.5]);
  near(toImage(b.left + 1, b.top, b, crop), [0.25, 0]);
  near(toView([3488, 100], b, zoomCrop([4000, 0], size)), [0, 400]);
});

test('a pointer outside the box is held at its edge', () => {
  const crop = zoomCrop([4000, 3000], size);
  near(toImage(-100, 100000, box(512, 512), crop), [3488, 3000]);
});

test('the device pixel ratio plays no part: the pointer and the box are in CSS pixels', () => {
  const crop = zoomCrop([2000, 1500], size);
  for (const zoomed of [1, 1.25, 2, 3]) {
    // A page zoom or a denser screen changes what a CSS pixel is, not the share of the box.
    const b = { left: 0, top: 0, width: 2048 / zoomed, height: 2048 / zoomed };
    near(toImage(1024 / zoomed, 512 / zoomed, b, crop), [2000, 1372]);
  }
  // The whole photograph, shown small.
  near(toImage(200, 150, { left: 0, top: 0, width: 400, height: 300 }, { x: 0, y: 0, w: 4000, h: 3000 }), [2000, 1500]);
});

test('arrows move by a pixel or a quarter, and stay in the photograph', () => {
  assert.deepEqual(nudge([10, 10], 'ArrowLeft', 1, size), [9, 10]);
  assert.deepEqual(nudge([10, 10], 'ArrowDown', 0.25, size), [10, 10.25]);
  assert.deepEqual(nudge([0.5, 2999.9], 'ArrowLeft', 1, size), [0, 2999.9]);
  assert.deepEqual(nudge([0.5, 2999.9], 'ArrowDown', 1, size), [0.5, 3000]);
  assert.equal(nudge([1, 1], 'Enter', 1, size), null);
});

test('a stored mark has two decimals and stays inside', () => {
  assert.deepEqual(stored([1.23456, 3000.004], size), [1.23, 3000]);
});

test('a guide line shows where it crosses the crop, also with no vertex in it', () => {
  const crop = { x: 100, y: 100, w: 100, h: 100 };
  assert.ok(guideShows({ kind: 'line', points: [[0, 150], [1000, 150]] }, crop));
  assert.ok(guideShows({ kind: 'line', points: [[0, 0], [150, 150]] }, crop));
  assert.ok(!guideShows({ kind: 'line', points: [[0, 50], [1000, 50]] }, crop));
  assert.ok(!guideShows({ kind: 'line', points: [[0, 250], [90, 100], [90, 0]] }, crop));
});

test('a guide ring shows where its outline crosses the crop', () => {
  const crop = { x: 100, y: 100, w: 100, h: 100 };
  assert.ok(guideShows({ kind: 'ring', centre: [150, 150], radius: 8 }, crop));
  assert.ok(guideShows({ kind: 'ring', centre: [90, 150], radius: 20 }, crop));
  assert.ok(!guideShows({ kind: 'ring', centre: [50, 150], radius: 20 }, crop));
  // A ring that goes round the whole crop is not in it.
  assert.ok(!guideShows({ kind: 'ring', centre: [150, 150], radius: 500 }, crop));
});

test('a ring’s centre maps into the crop as a mark does', () => {
  const crop = zoomCrop([2000, 1500], size);
  near(toView([2000, 1500], box(512, 512), crop), [1024, 1024]);
  assert.ok(inCrop([2000, 1500], crop) && !inCrop([1000, 1500], crop));
});

test('the frame of a turned photograph is the one the region route cuts', async () => {
  const asked: string[] = [];
  const cuts = (w: number, h: number) => async (s: { width: number; height: number }) => {
    asked.push(`${s.width}x${s.height}`);
    return s.width <= w && s.height <= h;
  };
  // Stored 4000 x 3000 with an EXIF turn: the server reports it as 3000 x 4000.
  assert.deepEqual(await frameSize(size, cuts(3000, 4000)), { width: 3000, height: 4000 });
  assert.deepEqual(await frameSize(size, cuts(4000, 3000)), size);
  assert.deepEqual(await frameSize({ width: 100, height: 100 }, cuts(0, 0)), { width: 100, height: 100 });
  assert.deepEqual(asked, ['4000x3000', '4000x3000']);
});

const mark = (more: Partial<Mark>): Mark => ({ run_id: 'r', photo_id: 'a', name: 'a', x: 1, y: 2, by: 'hand', residual_px: null, flagged: false, unused: null, shown: 'none', after_figure: false, ...more });
const view = (more: Partial<PointView>): PointView => ({
  label: 'P1', reconstruction: null, marks: [], photographs: [], error: null,
  quality: { photographs: 0, angle_deg: null, spread_units: null, spread_m: null, why: null, warning: null }, ...more
});

test('one photograph’s mark: the hand’s, else the file’s that is used', () => {
  const both = view({ marks: [mark({ by: 'file', x: 9, unused: 'replaced by a hand mark' }), mark({})] });
  assert.equal(handMark(both, 'r/a')!.x, 1);
  assert.equal(markOn(view({ marks: [mark({ by: 'file', x: 9 })] }), 'r/a')!.x, 9);
  assert.equal(markOn(view({ marks: [mark({ by: 'file', unused: 'why' })] }), 'r/a'), null);
  assert.equal(handMark(view({ marks: [mark({ by: 'file' })] }), 'r/a'), null);
});

test('next and previous follow the offered order', () => {
  const offered = ['a', 'b', 'c'].map((id) => ({ run_id: 'r', photo_id: id }) as Offered);
  assert.equal(step(offered, 'r/a', 1)!.photo_id, 'b');
  assert.equal(step(offered, 'r/a', -1)!.photo_id, 'c');
  assert.equal(step(offered, 'r/marked', 1)!.photo_id, 'a');
  assert.equal(step([], null, 1), null);
});

test('marking opens at the first point with fewer than two marks', () => {
  const row = (label: string, hand: number, file = 0) => ({ label, hand, file, role: null, usable: false });
  assert.equal(firstToMark([row('P3', 2), row('P1', 1, 1), row('P2', 1)]), 'P2');
  assert.equal(firstToMark([row('P3', 2)]), 'P3');
  assert.equal(marksCount(row('P1', 2, 1)), '2 by hand, 1 from the file');
  assert.equal(marksCount(row('P1', 0)), 'none');
});

test('the words say a distance only where the server gives metres', () => {
  const q = { photographs: 2, angle_deg: 31.4, spread_units: 0.02, spread_m: null, why: null, warning: 'with two photographs a wrong mark cannot be seen; mark a third' };
  assert.deepEqual(qualityLines(view({ quality: q })), ['Marked in 2 photographs.', 'Widest angle between them: 31 degrees.', 'With two photographs a wrong mark cannot be seen; mark a third.']);
  assert.ok(qualityLines(view({ quality: { ...q, spread_m: 0.0042 } })).includes('These marks fix the point to about 4.2 mm if every mark is within 1 px of the target.'));
  assert.ok(qualityLines(view({ quality: { ...q, spread_m: 1.26 } })).includes('These marks fix the point to about 1.3 m if every mark is within 1 px of the target.'));
});

test('with a flag on more than one mark, none is singled out', () => {
  const two = view({ marks: [mark({ flagged: true }), mark({ photo_id: 'b', flagged: true })] });
  assert.ok(oneIsOff(two) && qualityLines(two).includes('One of these marks is off.'));
  assert.ok(!oneIsOff(view({ marks: [mark({ flagged: true })] })));
});

test('a click in the zoom places a pending mark, which only Save or Enter stores', () => {
  assert.deepEqual(clicked(null, [10.004, 20], true, 1), [10, 20]);
  assert.deepEqual(clicked([1, 1], [5, 6], true, 1), [5, 6]);
  assert.deepEqual(saveable([5, 6], true), [5, 6]);
  assert.equal(saveable(null, true), null);
});

test('nothing is pending or stored before the crop has loaded', () => {
  assert.equal(clicked(null, [5, 6], false, 1), null);
  assert.equal(nudged(null, [5, 6], 'ArrowLeft', 1, size, false), null);
  assert.equal(saveable([5, 6], false), null);
});

test('a double click places nothing more', () => {
  assert.equal(clicked(null, [5, 6], true, 2), null);
  assert.deepEqual(clicked([1, 1], [5, 6], true, 2), [1, 1]);
});

test('arrows move the pending mark, or start it where the mark stands', () => {
  assert.deepEqual(nudged(null, [10, 10], 'ArrowLeft', 1, size, true), [9, 10]);
  assert.deepEqual(nudged([9, 10], [10, 10], 'ArrowDown', 0.25, size, true), [9, 10.25]);
  // Cut again about a pending mark that left the crop: it moves on.
  assert.deepEqual(nudged([9, 10], [10, 10], 'ArrowLeft', 1, size, false), [8, 10]);
  assert.equal(nudged(null, [10, 10], 'Enter', 1, size, true), null);
});

test('Escape discards a pending mark, then leaves the zoom, then closes', () => {
  assert.equal(escaping([1, 1], true), 'discard');
  assert.equal(escaping(null, true), 'leave');
  assert.equal(escaping(null, false), 'close');
});

test('Delete removes only from inside the panel and not from a field', () => {
  for (const key of ['Delete', 'Backspace']) {
    assert.ok(removalKey(key, true, false));
    assert.ok(!removalKey(key, false, false));
    assert.ok(!removalKey(key, true, true));
  }
  assert.ok(!removalKey('n', true, false));
});

test('a role refused the marks changes nothing of the points', () => {
  assert.ok(!mayChange(403));
  for (const status of [null, 404, 409, 500]) assert.ok(mayChange(status));
});

test('the panel’s words do not tell the person to follow the ring', () => {
  const panel = source('MarkPanel.svelte');
  assert.ok(panel.includes('The ring is where your earlier marks put the point. Mark what you see; if the target is not in it, an earlier mark is wrong.'));
  assert.doesNotMatch(panel, /look within it/);
});

// ADR-0050: nothing of the survey guides the hand. The marking panel may not be able to reach it.
// MarkPanel draws and marks; MarkPoint gives it the surveyed points' routes, MarkBarEnd the scale
// bars' (ADR-0051).
const source = (name: string) => readFileSync(new URL(`../src/lib/${name}`, import.meta.url), 'utf8');
const PANELS = ['MarkPanel.svelte', 'MarkPoint.svelte', 'MarkBarEnd.svelte'];

test('the marking panel imports nothing that carries a surveyed position or an error', () => {
  const allowed: Record<string, string[]> = {
    'MarkPanel.svelte': ['svelte', './api.ts', './marking.ts', './PointMark.svelte', './ui/Dialog.svelte'],
    'MarkPoint.svelte': ['./api.ts', './marking.ts', './MarkPanel.svelte'],
    'MarkBarEnd.svelte': ['svelte', './api.ts', './marking.ts', './MarkPanel.svelte'],
    'marking.ts': [],
    'PointMark.svelte': ['./checkViews.ts'],
    'ui/Dialog.svelte': ['svelte']
  };
  for (const [file, imports] of Object.entries(allowed)) {
    const found = [...source(file).matchAll(/(?:\bfrom\s+|\bimport\s*\(\s*|\bimport\s+)['"]([^'"]+)['"]/g)].map((m) => m[1]);
    assert.deepEqual([...new Set(found)].sort(), [...imports].sort(), file);
  }
  // From checkViews the mark's drawing takes types only.
  for (const file of Object.keys(allowed)) {
    for (const line of source(file).split('\n')) if (line.includes('checkViews.ts')) assert.match(line, /^\s*import type\b/, `${file}: ${line.trim()}`);
  }
  assert.match(source('PointMark.svelte'), /import type \{[^}]*\} from '\.\/checkViews\.ts'/);
});

test('the marking panel asks only the marking, photograph, region and thumbnail routes', () => {
  const asks: Record<string, string[]> = {
    'MarkPanel.svelte': ['photo', 'region', 'targetCentre', 'thumb'],
    'MarkPoint.svelte': ['marksOverview', 'marksPoint', 'putMark', 'removeMark'],
    'MarkBarEnd.svelte': ['barEnd', 'bars', 'putBarEnd', 'removeBarEnd']
  };
  for (const file of PANELS) {
    const panel = source(file);
    const calls = [...new Set([...panel.matchAll(/(?<![./])\bapi\s*\.\s*(\w+)/g)].map((m) => m[1]))].sort();
    assert.deepEqual(calls, asks[file], file);
    assert.doesNotMatch(panel, /\bfetch\s*\(|\brequest\s*[<(]|XMLHttpRequest|EventSource|\bapi\s*\[|\{\s*\.\.\.\s*api\b/, file);
    // `api` stands only before one of those names: no alias, no destructuring, no passing on.
    const code = panel.replace(/^\s*import [^\n]*$/gm, '');
    for (const m of code.matchAll(/(?<![./\w])api\b/g)) {
      assert.match(code.slice(m.index), new RegExp(`^api\\.(${asks[file].join('|')})\\b`), `${file}: ${code.slice(m.index, m.index + 40)}`);
    }
    assert.doesNotMatch(panel, /\bgetContext\b|\$page\b|\$app\//, file);
  }
  const api = source('api.ts');
  const route = (name: string) => new RegExp(`\\n  ${name}: [\\s\\S]*?(/projects/[^\`]*)\``).exec(api)![1];
  for (const name of asks['MarkPoint.svelte']) assert.match(route(name), /^\/projects\/\$\{id\}\/check-points\/marks(\/point)?(\?|$)/, name);
  // From the photograph alone (ADR-0053): a pixel goes, a pixel or nothing comes.
  assert.match(route('targetCentre'), /^\/projects\/\$\{id\}\/photos\/\$\{enc\(runId\)\}\/\$\{enc\(photoId\)\}\/target-centre\?\$\{query\}$/);
  assert.match(api, /targetCentre: [^\n]*\n\s*const query = new URLSearchParams\(\{ x: String\(at\[0\]\), y: String\(at\[1\]\) \}\);/);
  assert.equal(route('bars'), '/projects/${id}/bars${ofPass(pass)}');
  for (const name of ['barEnd', 'putBarEnd', 'removeBarEnd']) assert.match(route(name), /^\/projects\/\$\{id\}\/bars\/\$\{[^}]+\}\/ends\/\$\{end\}(\?|$)/, name);
});

const propsOf = (name: string) =>
  /let \{([\s\S]*?)\}: \{/.exec(source(name))![1].split(',').map((p) => p.split('=')[0].trim()).filter(Boolean);
const uses = (name: string, component: string) => [...source(name).matchAll(new RegExp(`<${component}\\b([\\s\\S]*?)/>`, 'g'))].map((m) => m[1].trim());

test('the report gives the panel the project, a label and nothing of the figures', () => {
  assert.deepEqual(uses('CheckPoints.svelte', 'MarkPoint'), ['{project} start={at || null} onclose={closeMarking} onchange={() => (marked = true)}']);
  assert.deepEqual(propsOf('MarkPoint.svelte'), ['project', 'start', 'onclose', 'onchange']);
  assert.deepEqual(uses('MarkPoint.svelte', 'MarkPanel'), ['{project} {source} {start} {onclose} {onchange}']);
  assert.deepEqual(propsOf('MarkPanel.svelte'), ['project', 'source', 'start', 'onclose', 'onchange']);
  assert.deepEqual(uses('MarkBarEnd.svelte', 'MarkPanel'), ['{project} {source} {onclose} {onchange}']);
  // Nothing else hands the panel a source.
  const all = readdirSync(new URL('../src/', import.meta.url), { recursive: true }) as string[];
  const users = all.filter((f) => f.endsWith('.svelte') && /<MarkPanel\b|\bMarkPanel\.svelte/.test(readFileSync(new URL(`../src/${f}`, import.meta.url), 'utf8')));
  assert.deepEqual(users.map((f) => f.split('/').at(-1)).sort(), ['MarkBarEnd.svelte', 'MarkPoint.svelte']);
});

test('a found centre moves the pending mark only while it is the mark that was asked about', () => {
  const asked: [number, number] = [10, 20];
  assert.deepEqual(answered(asked, asked, [12.504, 19], size), [12.5, 19]);
  // A later click or arrow, a save or a discard: the answer comes too late.
  for (const now of [[10, 20], [11, 20], null] as ([number, number] | null)[]) assert.equal(answered(now, asked, [12.5, 19], size), null);
  assert.equal(answered(asked, asked, null, size), null);
});

test('the panel asks for the centre on a click and on C, and never saves by itself', () => {
  const panel = source('MarkPanel.svelte');
  assert.match(panel, /k === 'c' && crop && pending/);
  assert.match(panel, /Moved to the target’s centre\./);
  assert.match(panel, /Use my click/);
  const asks = /async function centre\([\s\S]*?\n  \}/.exec(panel)![0];
  assert.doesNotMatch(asks, /save|source\.put|change\(/);
});
