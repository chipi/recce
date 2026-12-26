import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { copyText } from '../src/lib/clipboard.ts';
import { middle } from '../src/lib/names.ts';
import { BUNDLED_DEV, LICENCES } from '../src/lib/licences.ts';

test('a line is copied where the browser has a clipboard', async () => {
  const held: string[] = [];
  let selected = 0;
  const clipboard = { writeText: async (t: string) => void held.push(t) };
  assert.equal(await copyText('x', () => (selected += 1), clipboard), 'copied');
  assert.deepEqual(held, ['x']);
  assert.equal(selected, 0);
});

test('without a clipboard, or refused one, the line is selected', async () => {
  let selected = 0;
  assert.equal(await copyText('x', () => (selected += 1), undefined), 'select');
  const refusing = { writeText: async () => Promise.reject(new Error('denied')) };
  assert.equal(await copyText('x', () => (selected += 1), refusing), 'select');
  assert.equal(selected, 2);
});

test('a long file name keeps its start and its end', () => {
  assert.equal(middle('DSC_0645.NEF', 14), 'DSC_0645.NEF');
  const short = middle('2026-12-24_harbour_survey_port_side_0645.NEF', 16);
  assert.equal([...short].length, 16);
  assert.ok(short.startsWith('2026-1') && short.endsWith('_0645.NEF'), short);
});

test('every package the pages are built from is listed with its licence', () => {
  const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
  const listed = new Set(LICENCES.map((l) => l.from));
  const shipped = [...Object.keys(pkg.dependencies), ...BUNDLED_DEV];
  assert.deepEqual(shipped.filter((name) => !listed.has(name)), [], 'shipped without a licence');
  assert.deepEqual([...listed].filter((name) => !shipped.includes(name)), [], 'listed and not shipped');
  for (const l of LICENCES) assert.ok(existsSync(new URL(`../static${l.href}`, import.meta.url)), l.href);
});
