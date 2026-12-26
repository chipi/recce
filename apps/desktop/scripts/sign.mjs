// Signs "Recce Studio.app" with a Developer ID and notarises it: node scripts/sign.mjs [APP]
// Every input comes from the environment; none is kept in the repository.
import { execFileSync } from 'node:child_process';
import { existsSync, rmSync } from 'node:fs';
import path from 'node:path';
import { missingSigning, SIGNING } from './checks.mjs';

const missing = missingSigning(process.env);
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
const engine = path.join(app, 'Contents', 'Resources', 'engine') + path.sep;
const entitled = (name) => path.join(desktop, 'entitlements', `${name}.plist`);

await sign({
  app,
  identity: process.env.RECCE_SIGN_IDENTITY,
  platform: 'darwin',
  preAutoEntitlements: false,
  // V8 compiles as it runs; the Python gets nothing until a test shows it needs something.
  optionsForFile: (file) => ({
    hardenedRuntime: true,
    entitlements: entitled(file.startsWith(engine) ? 'python' : 'electron')
  })
});
await notarize({
  appPath: app,
  appleApiKey: process.env.RECCE_NOTARY_KEY,
  appleApiKeyId: process.env.RECCE_NOTARY_KEY_ID,
  appleApiIssuer: process.env.RECCE_NOTARY_ISSUER
});
execFileSync('codesign', ['--verify', '--deep', '--strict', app], { stdio: 'inherit' });
execFileSync('spctl', ['--assess', '--type', 'execute', '--verbose', app], { stdio: 'inherit' });

// What an update feed points at: the app as signed and stapled.
const archive = path.join(path.dirname(app), 'Recce Studio-arm64.zip');
rmSync(archive, { force: true });
execFileSync('ditto', ['-c', '-k', '--sequesterRsrc', '--keepParent', app, archive], { stdio: 'inherit' });
console.log(`sign: signed, notarised and stapled; ${archive}`);
