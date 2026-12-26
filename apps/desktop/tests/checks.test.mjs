import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { missingSigning, packed, tooNew, wheelNeeds } from '../scripts/checks.mjs';

test('a wheel’s oldest macOS is read from its name', () => {
  assert.equal(wheelNeeds('a-1-cp312-cp312-macosx_14_0_arm64.whl'), 14);
  assert.equal(wheelNeeds('a-1-cp312-abi3-macosx_10_12_x86_64.macosx_11_0_arm64.whl'), 10);
  assert.equal(wheelNeeds('a-1-py3-none-any.whl'), 0);
  assert.deepEqual(tooNew(['x-macosx_15_0_arm64.whl', 'y-macosx_26_0_arm64.whl']), ['y-macosx_26_0_arm64.whl']);
});

test('signing without its inputs names each one and signs nothing', () => {
  assert.deepEqual(missingSigning({ RECCE_SIGN_IDENTITY: 'x', RECCE_NOTARY_KEY: '/k' }), [
    'RECCE_NOTARY_KEY_ID',
    'RECCE_NOTARY_ISSUER'
  ]);
  const got = spawnSync(process.execPath, ['scripts/sign.mjs'], {
    cwd: new URL('..', import.meta.url),
    env: {},
    encoding: 'utf8'
  });
  assert.equal(got.status, 2);
  assert.match(got.stderr, /nothing was signed.*RECCE_SIGN_IDENTITY.*RECCE_NOTARY_ISSUER/s);
});

test('the app’s archive takes its own files and no stray one', () => {
  for (const file of ['', '/package.json', '/main.mjs', '/preload.cjs', '/lib', '/lib/guard.mjs', '/assets', '/assets/icon.png', '/assets/trayTemplate@2x.png']) {
    assert.equal(packed(file), true, file);
  }
  for (const file of [
    '/.env', '/AuthKey_X.p8', '/lib/.env', '/lib/key.p8', '/assets/key.p8', '/assets/icon.svg', '/tests', '/scripts/sign.mjs',
    '/README.md', '/package-lock.json', '/node_modules', '/notes.txt', '/entitlements/electron.plist'
  ]) {
    assert.equal(packed(file), false, file);
  }
});

test('every module the app imports is one it packs', () => {
  const root = new URL('..', import.meta.url);
  for (const file of ['main.mjs', ...readdirSync(new URL('lib/', root)).map((f) => `lib/${f}`)]) {
    assert.equal(packed(`/${file}`), true, file);
    for (const [, from] of readFileSync(new URL(file, root), 'utf8').matchAll(/from '([^']+)'/g)) {
      assert.ok(from.startsWith('.') || from.startsWith('node:') || from === 'electron', `${file} imports ${from}`);
    }
  }
});
