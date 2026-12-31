// Signs "Recce Studio.app" with a Developer ID, notarises it and makes the disk image of the signed
// app: node scripts/sign.mjs [APP]. Every input comes from the environment; none is kept in the
// repository. RECCE_SIGN_IDENTITY=- rehearses it: ad hoc, hardened, nothing sent to Apple.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { artifacts, rehearsalEntitlements, SIGNING, signingPlan } from './checks.mjs';
import { diskImage } from './mac.mjs';

const { identity, rehearsal, missing } = signingPlan(process.env);
if (missing.length) {
  console.error(`sign: nothing was signed. Set ${missing.map((name) => `${name} (${SIGNING[name]})`).join(', ')}.`);
  process.exit(2);
}
const desktop = path.resolve(import.meta.dirname, '..');
const app = path.resolve(process.argv[2] ?? path.join(desktop, '..', '..', 'dist', 'desktop', 'Recce Studio.app'));
if (!existsSync(app)) {
  console.error(`sign: no app at ${app}: run "node scripts/package.mjs" first.`);
  process.exit(2);
}

const { sign } = await import('@electron/osx-sign');
const { notarize } = await import('@electron/notarize');
const out = path.dirname(app);
const engine = path.join(app, 'Contents', 'Resources', 'engine') + path.sep;
const scratch = rehearsal ? mkdtempSync(path.join(out, 'rehearsal-')) : null;
const entitled = (name) => {
  const own = path.join(desktop, 'entitlements', `${name}.plist`);
  if (!rehearsal) return own;
  const made = path.join(scratch, `${name}.plist`);
  writeFileSync(made, rehearsalEntitlements(readFileSync(own, 'utf8')));
  return made;
};
const codesign = (args) => execFileSync('codesign', args, { stdio: 'inherit' });

await sign({
  app,
  identity,
  identityValidation: !rehearsal,
  platform: 'darwin',
  preAutoEntitlements: false,
  preEmbedProvisioningProfile: false,
  // V8 compiles as it runs; the Python gets nothing until a test shows it needs something.
  optionsForFile: (file) => ({
    hardenedRuntime: true,
    ...(rehearsal ? { timestamp: 'none' } : {}),
    entitlements: entitled(file.startsWith(engine) ? 'python' : 'electron')
  })
});
codesign(['--verify', '--deep', '--strict', app]);
if (scratch) rmSync(scratch, { recursive: true, force: true });

const about = JSON.parse(readFileSync(path.join(desktop, 'package.json'), 'utf8'));
const dmg = path.join(out, artifacts('darwin', about.version)[0]);
// No image: it would take the place of the one for download with an app signed for a test.
if (rehearsal) {
  console.log(`sign: rehearsed: ${app} is signed ad hoc under the hardened runtime, nothing sent to Apple`);
  process.exit(0);
}

const credentials = {
  appleApiKey: process.env.RECCE_NOTARY_KEY,
  appleApiKeyId: process.env.RECCE_NOTARY_KEY_ID,
  appleApiIssuer: process.env.RECCE_NOTARY_ISSUER
};
await notarize({ appPath: app, ...credentials });
execFileSync('spctl', ['--assess', '--type', 'execute', '--verbose', app], { stdio: 'inherit' });

// What an update feed points at: the app as signed and stapled.
const archive = path.join(out, 'Recce Studio-arm64.zip');
rmSync(archive, { force: true });
execFileSync('ditto', ['-c', '-k', '--sequesterRsrc', '--keepParent', app, archive], { stdio: 'inherit' });

// The first download: the disk image of the stapled app, itself signed, notarised and stapled.
diskImage(app, dmg);
codesign(['--sign', identity, '--timestamp', dmg]);
await notarize({ appPath: dmg, ...credentials });
execFileSync('spctl', ['--assess', '--type', 'open', '--context', 'context:primary-signature', '--verbose', dmg], { stdio: 'inherit' });
console.log(`sign: signed, notarised and stapled; ${dmg} and ${archive}`);
