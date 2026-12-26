// Builds "Recce Studio.app" for Apple silicon, unsigned (ad hoc): node scripts/package.mjs [--ui DIR] [--out DIR]
import { execFileSync, spawnSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { MIN_MACOS, tooNew } from './checks.mjs';

const desktop = path.resolve(import.meta.dirname, '..');
const repo = path.resolve(desktop, '..', '..');
const NAME = 'Recce Studio';

const { values } = parseArgs({ options: { ui: { type: 'string' }, out: { type: 'string' } } });
const ui = path.resolve(values.ui ?? path.join(repo, 'apps', 'studio', 'build'));
const out = path.resolve(values.out ?? path.join(repo, 'dist', 'desktop'));

const fail = (message) => {
  console.error(`package: ${message}`);
  process.exit(1);
};
const run = (program, args, options) => execFileSync(program, args, { stdio: 'inherit', ...options });

if (process.platform !== 'darwin' || process.arch !== 'arm64') fail('the app is built on an Apple silicon Mac');
if (!existsSync(path.join(ui, 'index.html'))) fail(`no built Studio at ${ui}: run "npm run build" in apps/studio, or name one with --ui`);
// A running Studio serves these two.
for (const served of ['agent', 'server']) {
  const kept = path.join(repo, 'dist', served);
  if (out === kept || out.startsWith(kept + path.sep)) fail(`${out} is what a Studio serves: choose another --out`);
}

const stage = path.join(out, 'stage');
rmSync(stage, { recursive: true, force: true });
const built = path.join(stage, 'engine-dist');
const wheelDir = path.join(stage, 'wheels');
mkdirSync(built, { recursive: true });
mkdirSync(wheelDir);

// The same Python and wheels a render node gets (`make dist`), for this platform only.
run('uv', ['build', '--wheel', '--out-dir', built], { cwd: repo });
run('uv', ['run', '--frozen', '--no-sync', '--with', 'pip', 'python', 'scripts/dist_platforms.py', built,
  '--platform', 'macos-arm64', '--cache', path.join(out, '.cache')], { cwd: repo });

const said = Object.fromEntries(
  readFileSync(path.join(built, 'platform-macos-arm64.env'), 'utf8').trim().split('\n').map((line) => line.split('='))
);
if (said.SKIPPED) fail(`no wheel for ${said.SKIPPED}`);
run('tar', ['-xzf', path.join(built, said.PYTHON), '-C', stage]);
run('tar', ['-xf', path.join(built, said.WHEELS), '-C', wheelDir]);
const young = tooNew(readdirSync(wheelDir));
if (young.length) fail(`these need a macOS newer than ${MIN_MACOS}: ${young.join(', ')}`);

const engine = path.join(stage, 'engine');
renameSync(path.join(stage, 'python'), engine);
const python = path.join(engine, 'bin', 'python3');
const pip = ['-I', '-B', '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--no-index', '--no-deps', '--no-compile'];
run(python, [...pip, '--require-hashes', '-r', path.join(built, said.REQUIREMENTS)], { cwd: wheelDir });
const recon = readdirSync(built).find((f) => f.startsWith('recon-') && f.endsWith('.whl'));
run(python, [...pip, path.join(built, recon)]);

// Launchers and pip's records of where a wheel came from name this machine's folders.
for (const file of readdirSync(path.join(engine, 'bin'))) {
  if (!file.startsWith('python')) rmSync(path.join(engine, 'bin', file));
}
const lib = path.join(engine, 'lib');
for (const found of readdirSync(lib, { recursive: true })) {
  if (path.basename(found) === 'direct_url.json') rmSync(path.join(lib, found));
}
// Compiled now: the app writes nothing into its bundle. Some packages ship files that do not compile.
const compiled = spawnSync(python, ['-I', '-m', 'compileall', '-q', '-q', '-j', '0', '-f', '--invalidation-mode', 'unchecked-hash',
  '-s', engine, lib], { stdio: 'inherit' });
if (compiled.error) fail(compiled.error.message);

const { packager } = await import('@electron/packager');
const about = JSON.parse(readFileSync(path.join(desktop, 'package.json'), 'utf8'));
const reads = (what) => `Recce Studio reads photographs and videos from ${what} when you import them or keep a catalog there.`;
const [packed] = await packager({
  dir: desktop,
  out: path.join(stage, 'app'),
  name: NAME,
  platform: 'darwin',
  arch: 'arm64',
  electronVersion: about.devDependencies.electron,
  appBundleId: 'net.recce.studio',
  appCategoryType: 'public.app-category.photography',
  appVersion: about.version,
  icon: path.join(desktop, 'assets', 'icon.icns'),
  asar: true,
  prune: true,
  ignore: [/^\/(tests|scripts|python|entitlements)($|\/)/, /^\/(README\.md|\.gitignore|package-lock\.json)$/],
  extendInfo: {
    LSMinimumSystemVersion: `${MIN_MACOS}.0`,
    NSDesktopFolderUsageDescription: reads('the Desktop folder'),
    NSDocumentsFolderUsageDescription: reads('the Documents folder'),
    NSDownloadsFolderUsageDescription: reads('the Downloads folder'),
    NSRemovableVolumesUsageDescription: reads('cards and external disks'),
    NSNetworkVolumesUsageDescription: reads('network drives'),
    NSLocalNetworkUsageDescription: 'Recce Studio talks to your phones, render servers and nodes on your network.'
  }
});

const bundle = path.join(packed, `${NAME}.app`);
const resources = path.join(bundle, 'Contents', 'Resources');
// Copied here rather than as the packager's extra resources: the interpreter's links stay relative.
const put = (from, to) => cpSync(from, path.join(resources, to), { recursive: true, verbatimSymlinks: true });
put(engine, 'engine');
put(ui, 'studio-ui');
put(path.join(desktop, 'python', 'supervised.py'), path.join('launcher', 'supervised.py'));
put(path.join(repo, 'LICENSE'), 'LICENSE');
for (const file of ['LICENSE', 'LICENSES.chromium.html']) put(path.join(packed, file), path.join('electron-licenses', file));

// What a stock Electron lets another program do with the app's own permissions is switched off, and
// the app's code is read only from the archive whose digest the packager recorded.
const { flipFuses, FuseV1Options, FuseVersion } = await import('@electron/fuses');
await flipFuses(bundle, {
  version: FuseVersion.V1,
  [FuseV1Options.RunAsNode]: false,
  [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
  [FuseV1Options.EnableNodeCliInspectArguments]: false,
  [FuseV1Options.OnlyLoadAppFromAsar]: true,
  [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
  [FuseV1Options.EnableCookieEncryption]: true,
  [FuseV1Options.GrantFileProtocolExtraPrivileges]: false
});

// Ad hoc: enough to run here, and no more. Gatekeeper refuses it on another Mac.
run('codesign', ['--force', '--deep', '--sign', '-', bundle]);

const app = path.join(out, `${NAME}.app`);
rmSync(app, { recursive: true, force: true });
renameSync(bundle, app);
rmSync(stage, { recursive: true, force: true });
console.log(`package: ${app} (unsigned, ad hoc; sign with scripts/sign.mjs)`);
