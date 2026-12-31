import { test } from 'node:test';
import assert from 'node:assert/strict';
import { byKind, countWords, detailsText, filterParts, termsLine, versionRows } from '../src/lib/about.ts';
import type { About, LicenceFamily, LicencePart } from '../src/lib/api.ts';

const about: About = {
  version: '0.1.0',
  build: null,
  packaged: false,
  installed: false,
  python: '3.12.8',
  system: 'Darwin',
  release: '15.1',
  kernel: '25.2.0',
  machine: 'arm64',
  licence: { package: null, source: 'MIT' },
  api: 1,
  min_app_api: 1,
  this_computer: { state: 'off', reason: 'not_requested' },
  programs: [{ name: 'brush', title: 'Brush', version: '0.3.0' }]
};

const part = (name: string, family: string, licence: string): LicencePart => ({ name, version: '1.0', kind: 'library', licence, family, permissive: null, in: [] });
const family = (name: string): LicenceFamily => ({ name, licences: '', asks: '', parts: 1 });
const parts = [part('zlib', 'permissive', 'Zlib'), part('Alpha', 'permissive', 'MIT'), part('suite', 'program copyleft', 'GPL-2.0-or-later')];

test('the copied details say what a bug report needs', () => {
  assert.equal(
    detailsText(about),
    'Recce Studio\nRecce: 0.1.0\nBuild: none (a checkout)\nRuns: from source\nSystem: macOS 15.1, kernel 25.2.0, arm64\nPython: 3.12.8\nPhone API: 1, apps from 1\nServer and node here: not run by this Studio\nBrush: 0.3.0'
  );
});

test('an installation is not called the packaged app, and its terms are as its build wrote them', () => {
  const rows = new Map(versionRows({ ...about, installed: true }));
  assert.equal(rows.get('Runs'), 'an installation');
  assert.equal(rows.get('Build'), 'not noted');
  assert.equal(termsLine(about), 'The desktop app is passed on under GPL-3.0-or-later; the source is MIT.');
  assert.equal(termsLine({ ...about, licence: { package: 'GPL-3.0-or-later', source: 'MIT' } }), 'This copy is passed on under GPL-3.0-or-later; the source is MIT.');
});

test('the packaged app and another system are named as they are', () => {
  const rows = new Map(versionRows({ ...about, packaged: true, build: 'abc123', system: 'Linux', release: 'ubuntu 24.04', kernel: '6.8.0', programs: [] }));
  assert.equal(rows.get('Runs'), 'the packaged app');
  assert.equal(rows.get('Build'), 'abc123');
  assert.equal(rows.get('System'), 'Linux ubuntu 24.04, kernel 6.8.0, arm64');
  // Windows says one version, and a Linux without its distribution's file says none.
  const system = (over: Partial<About>) => new Map(versionRows({ ...about, ...over })).get('System');
  assert.equal(system({ system: 'Windows', release: '10.0.22631', kernel: '' }), 'Windows 10.0.22631, arm64');
  assert.equal(system({ system: 'Linux', release: '', kernel: '6.8.0' }), 'Linux, kernel 6.8.0, arm64');
  assert.equal(new Map(versionRows({ ...about, packaged: true })).get('Build'), 'not noted');
  assert.ok(!rows.has('Brush'));
});

test('the filter looks at names and licences', () => {
  assert.deepEqual(filterParts(parts, ' gpl ').map((p) => p.name), ['suite']);
  assert.deepEqual(filterParts(parts, 'ALPHA').map((p) => p.name), ['Alpha']);
  assert.equal(filterParts(parts, '  ').length, 3);
});

test('the kind that asks most stands first, its parts by name; an emptied kind is left out', () => {
  const families = [family('permissive'), family('font licence'), family('program copyleft')];
  const groups = byKind(families, parts);
  assert.deepEqual(groups.map((g) => g.family.name), ['program copyleft', 'permissive']);
  assert.deepEqual(groups[1].parts.map((p) => p.name), ['Alpha', 'zlib']);
  assert.deepEqual(families.map((f) => f.name), ['permissive', 'font licence', 'program copyleft']);
});

test('the count says how many of how many', () => {
  assert.equal(countWords(159, 159), '159 parts');
  assert.equal(countWords(3, 159), '3 of 159 parts');
  assert.equal(countWords(1, 1), '1 part');
});
