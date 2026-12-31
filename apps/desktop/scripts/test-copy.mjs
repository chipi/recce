// A copy of a built Mac app for a test under a HOME of its own: node scripts/test-copy.mjs APP INTO
// The cookie key is switched off, since a HOME without a keychain makes macOS raise a question that
// holds up the quit. Everything else is as built.
import { execFileSync } from 'node:child_process';
import { cpSync, mkdirSync, rmSync } from 'node:fs';
import path from 'node:path';

const [app, into] = process.argv.slice(2);
if (!app || !into) {
  console.error('test-copy: name the app and the folder for its copy');
  process.exit(2);
}
const copy = path.resolve(into, path.basename(app));
rmSync(copy, { recursive: true, force: true });
mkdirSync(into, { recursive: true });
// The interpreter's links stay relative, so that the copy runs its own.
cpSync(app, copy, { recursive: true, verbatimSymlinks: true });
const { flipFuses, FuseV1Options, FuseVersion } = await import('@electron/fuses');
await flipFuses(copy, { version: FuseVersion.V1, [FuseV1Options.EnableCookieEncryption]: false });
// The flip changes the Electron framework, and macOS kills a program whose signature is broken: all
// of it is signed again, keeping what it was signed with.
execFileSync('codesign', ['--force', '--deep', '--preserve-metadata=entitlements,flags', '--sign', '-', copy], { stdio: 'inherit' });
execFileSync('codesign', ['--verify', '--deep', '--strict', copy], { stdio: 'inherit' });
console.log(`test-copy: ${copy}`);
