import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { artifacts, pythonVersion, rehearsalEntitlements, signingPlan, versionProblem } from '../scripts/checks.mjs';
import { appArmorProfile, debControl, debScripts, desktopEntry, DEPENDS, EXECUTABLE, INSTALL_DIR, sandboxScript } from '../scripts/linux-files.mjs';

const desktop = new URL('..', import.meta.url);
const read = (file) => readFileSync(new URL(file, desktop), 'utf8');

test('the Python version is read from the project’s own table', () => {
  assert.equal(pythonVersion('[build-system]\nversion = "9"\n\n[project]\nname = "recon"\nversion = "1.2.3"\n[tool.x]\nversion = "4"\n'), '1.2.3');
  assert.throws(() => pythonVersion('[project]\nname = "recon"\n'), /no version/);
});

test('a build fails when Python and Electron name different versions', () => {
  assert.equal(versionProblem('0.1.0', '0.1.0'), null);
  assert.match(versionProblem('0.2.0', '0.1.0'), /pyproject\.toml.*0\.2\.0.*apps\/desktop\/package\.json.*0\.1\.0/);
});

test('the two versions of this repository agree, the lock included', () => {
  const electron = JSON.parse(read('package.json')).version;
  assert.equal(versionProblem(pythonVersion(read('../../pyproject.toml')), electron), null);
  assert.equal(JSON.parse(read('package-lock.json')).version, electron);
});

test('the packages of each system are named with the version', () => {
  assert.deepEqual(artifacts('darwin', '1.0.0'), ['Recce-Studio-1.0.0-arm64.dmg']);
  assert.deepEqual(artifacts('linux', '1.0.0'), ['recce-studio_1.0.0_amd64.deb', 'recce-studio-1.0.0-linux-x86_64.tar.gz']);
});

test('the Linux package says what it is and what it needs', () => {
  const control = debControl({ version: '1.0.0', installedKb: 12 });
  assert.match(control, /^Package: recce-studio\nVersion: 1\.0\.0\nArchitecture: amd64\n/);
  assert.match(control, /\nInstalled-Size: 12\n/);
  assert.match(control, /\nDepends: libc6 \(>= 2\.38\), /);
  for (const needed of ['libegl1', 'libgl1', 'libgomp1', 'libnss3', 'libgbm1', 'libusb-1.0-0']) assert.ok(DEPENDS.includes(needed), needed);
  assert.match(control, /\nDescription: .*\n( .*\n)+$/);
});

test('the menu entry starts the app with no argument, which the app would refuse', () => {
  const entry = desktopEntry();
  assert.match(entry, new RegExp(`\\nExec=${INSTALL_DIR}/${EXECUTABLE}\\n`));
  assert.match(entry, new RegExp(`\\nIcon=${EXECUTABLE}\\n`));
  // The class the window carries, seen with xprop: else a dock shows it as a program of its own.
  assert.match(entry, new RegExp(`\\nStartupWMClass=${EXECUTABLE}\\n`));
  assert.doesNotMatch(entry, /%[fFuU]|--/);
});

test('the sandbox is set up, never switched off', () => {
  assert.match(appArmorProfile(), new RegExp(`profile ${EXECUTABLE} ${INSTALL_DIR}/${EXECUTABLE} flags=\\(unconfined\\) \\{\\s+userns,`));
  const { postinst, postrm } = debScripts();
  assert.match(postinst, /abi\/4\.0/);
  assert.match(postinst, /apparmor_parser/);
  assert.match(postrm, /rm -f \/etc\/apparmor\.d\/recce-studio/);
  for (const text of [appArmorProfile(), postinst, postrm, sandboxScript(), desktopEntry()]) {
    assert.doesNotMatch(text, /no-sandbox|apparmor_restrict_unprivileged_userns/);
  }
});

test('a profile is loaded only where AppArmor runs: elsewhere loading fails, and the script with it', () => {
  for (const text of [debScripts().postinst, sandboxScript()]) {
    assert.match(text, /aa-enabled --quiet/);
    assert.ok(text.indexOf('aa-enabled --quiet') < text.indexOf('apparmor_parser --replace'));
  }
});

test('an install, an update and a removal touch nothing of the person’s', () => {
  const { postinst, postrm } = debScripts();
  for (const script of [postinst, postrm]) assert.doesNotMatch(script, /HOME|~\/|\/home|\.local|\.config|\.cache|Recce\//);
});

test('a certificate is all signing needs, and "-" rehearses it without one', () => {
  assert.deepEqual(signingPlan({ RECCE_SIGN_IDENTITY: '-' }), { identity: '-', rehearsal: true, missing: [] });
  const full = { RECCE_SIGN_IDENTITY: 'Developer ID Application: X', RECCE_NOTARY_KEY: '/k', RECCE_NOTARY_KEY_ID: 'i', RECCE_NOTARY_ISSUER: 'u' };
  assert.deepEqual(signingPlan(full), { identity: full.RECCE_SIGN_IDENTITY, rehearsal: false, missing: [] });
  assert.equal(signingPlan({}).missing.length, 4);
});

test('a rehearsal keeps the entitlements and only lets ad hoc libraries load', () => {
  for (const name of ['electron', 'python']) {
    const own = read(`entitlements/${name}.plist`);
    const made = rehearsalEntitlements(own);
    assert.match(made, /com\.apple\.security\.cs\.disable-library-validation<\/key>\s*<true\/>/);
    assert.equal(made.includes('allow-jit'), own.includes('allow-jit'));
    assert.doesNotMatch(own, /disable-library-validation/, 'the signed app keeps library validation');
  }
});
