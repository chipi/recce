import assert from 'node:assert/strict';
import test from 'node:test';
import {
  NONE, NO_FILTER, cellAt, describe, exposureLine, heldOnly, filtered, formatBytes, fromKey, gridHeight, isSelected, keyOf, layout,
  move, nextFilter, pagesFor, photoQuery, saidHeight, range, reflag, selectOf, selectOnly, selectedCount, strayLine, toggle, visible, withKeys, type PhotoRow
} from '../src/lib/library.ts';

test('a filter becomes the list query and the select form', () => {
  assert.equal(photoQuery(NO_FILTER), 'offset=0&limit=200&sort=taken');
  const f = { ...NO_FILTER, run: 'r1', flag: 'picks' as const, q: ' img 1 ', sort: 'name' as const };
  assert.deepEqual(selectOf(f), { run: 'r1', flag: 'none', q: 'img 1' });
  assert.equal(photoQuery(f, 400), 'run=r1&flag=none&q=img+1&offset=400&limit=200&sort=name');
  assert.equal(filtered(NO_FILTER), false);
  assert.equal(filtered({ ...NO_FILTER, attention: true }), true);
  assert.deepEqual(selectOf({ ...NO_FILTER, attention: true }), { status: 'attention' });
});

test('a range runs either way, toggling and adding keep the others', () => {
  assert.deepEqual(range(7, 3), [3, 7]);
  const one = selectOnly('r/a');
  const two = toggle(one, 'r/b');
  assert.deepEqual([...two.keys], ['r/a', 'r/b']);
  assert.deepEqual([...toggle(two, 'r/a').keys], ['r/b']);
  assert.equal(selectedCount(withKeys(two, ['r/b', 'r/c']), 100), 3);
  assert.equal(selectedCount({ all: true, keys: new Set() }, 5000), 5000);
  assert.equal(isSelected({ all: true, keys: new Set() }, 'r/z'), true);
  assert.equal(isSelected(NONE, 'r/z'), false);
});

test('a key splits at the run, and back', () => {
  assert.deepEqual(fromKey(keyOf({ run_id: 'r1', photo_id: 'a.jpg' })), { run_id: 'r1', photo_id: 'a.jpg' });
});

test('the grid renders only what is near the viewport', () => {
  const l = layout(1000, 160, 6);
  assert.equal(l.cols, 6);
  assert.equal(l.cell, 161);
  assert.equal(gridHeight(0, l), 0);
  assert.equal(gridHeight(13, l), 3 * l.row - 6);
  assert.deepEqual(cellAt(7, l), { x: 167, y: l.row });
  const [first, end] = visible(1000 * l.row, 800, 20000, l);
  assert.equal(first, 997 * 6);
  assert.ok(end - first < 100);
  assert.deepEqual(visible(0, 800, 4, l), [0, 4]);
  assert.deepEqual(visible(0, 800, 0, l), [0, 0]);
  // Scrolled past the end of a list that just got shorter.
  assert.deepEqual(visible(1e6, 800, 4, l), [0, 4]);
});

test('pages of 200 are asked for as the viewport nears them', () => {
  assert.deepEqual(pagesFor(0, 60, 5000), [0]);
  assert.deepEqual(pagesFor(170, 230, 5000), [0, 1]);
  assert.deepEqual(pagesFor(2500, 2540, 5000), [12]);
  assert.deepEqual(pagesFor(4960, 5000, 5000), [24]);
  assert.deepEqual(pagesFor(0, 0, 0), []);
});

test('arrows move the focus and stop at the edges', () => {
  assert.equal(move('ArrowRight', 0, 10, 4, 2), 1);
  assert.equal(move('ArrowUp', 2, 10, 4, 2), 2);
  assert.equal(move('ArrowDown', 1, 10, 4, 2), 5);
  assert.equal(move('ArrowDown', 7, 10, 4, 2), 9);
  assert.equal(move('ArrowDown', 9, 10, 4, 2), 9);
  assert.equal(move('PageDown', 0, 100, 4, 2), 8);
  assert.equal(move('PageUp', 5, 100, 4, 2), 1);
  assert.equal(move('End', 0, 10, 4, 2), 9);
  assert.equal(move('a', 0, 10, 4, 2), null);
});

test('counts change before the server answers, within bounds', () => {
  const numbers = {
    counts: { all: 3, rejected: 1, held: 0, damaged: 0 },
    runs: [{ run_id: 'r1', label: 'One', photos: 3, rejected: 1, started_at: null }],
    filtered: { all: 2, rejected: 0, picks: 2, attention: 1 }
  };
  const one = [{ run_id: 'r1', photo_id: 'a' }];
  const got = reflag(numbers, one, 'rejected');
  assert.equal(got.counts.rejected, 2);
  assert.equal(got.runs[0].rejected, 2);
  assert.deepEqual(got.filtered, { all: 2, rejected: 1, picks: 1, attention: 1 });
  const back = reflag(got, one, null);
  assert.equal(back.runs[0].rejected, 1);
  assert.deepEqual(back.filtered, numbers.filtered);
});

test('a cell says its badges in words', () => {
  const p = { name: 'a.dng', flag: 'rejected', raw: true, has_depth: false, attention: 'depth map is damaged' } as PhotoRow;
  assert.equal(describe(p), 'a.dng, rejected, RAW, depth map is damaged');
  assert.equal(heldOnly(p), false);
  assert.equal(heldOnly({ ...p, attention: 'held: blurred' }), true);
});

test('sizes and exposure are one line of what the file says', () => {
  assert.equal(formatBytes(0), '0 B');
  assert.equal(formatBytes(4_200_000), '4.2 MB');
  assert.equal(exposureLine({ focal_mm: 24, aperture: 2.8, shutter: '1/250', iso: 100 }), '24 mm · f/2.8 · 1/250 · ISO 100');
  assert.equal(exposureLine({ iso: null }), '');
});

test('the reason sorts the "Not placed" list and no other', () => {
  const unplaced = nextFilter(NO_FILTER, { unplaced: true });
  assert.equal(nextFilter(unplaced, { sort: 'why' }).sort, 'why');
  assert.match(photoQuery(nextFilter(unplaced, { sort: 'why' })), /status=unplaced.*sort=why/);
  assert.equal(nextFilter({ ...unplaced, sort: 'why' }, { unplaced: false }).sort, 'taken');
  assert.equal(nextFilter({ ...unplaced, sort: 'name' }, { unplaced: false }).sort, 'name');
});

test('the room under a cell holds the longest sentence at any width', () => {
  assert.equal(saidHeight(96), 70);
  assert.equal(saidHeight(256), 42);
  assert.ok(saidHeight(20) >= 14 * 15 && saidHeight(20) < 14 * 17);
});

test('a cell says why it was not placed, and that a placement is less sure', () => {
  const row = { name: 'a.jpg', placed: false, said: 'Blurred' } as PhotoRow;
  assert.equal(describe(row), 'a.jpg, not placed by the full pass, Blurred');
  assert.equal(describe({ name: 'b.jpg', placed: true, relaxed: true } as PhotoRow), 'b.jpg, placed with relaxed thresholds');
});

test('a stray picture is said with its size against the rest, and whether it still goes in', () => {
  const one = { run_id: 'r', photo_id: '1.png', name: 'overview.png', width: 1053, height: 810, rest: [4896, 3672] as [number, number] };
  assert.equal(strayLine('left_out', [one]), '1 picture left out of full passes: no camera data, 1053 × 810 against 4896 × 3672 for the rest.');
  assert.equal(
    strayLine('suggested', [one, { ...one, photo_id: '2.png' }]),
    '2 pictures look stray: no camera data, 1053 × 810 against 4896 × 3672 for the rest. They still go into a full pass: reject them in the library to leave them out.'
  );
  assert.equal(heldOnly({ attention: 'left out: no camera data and not the size of the others' } as PhotoRow), true);
});
