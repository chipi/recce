// Builds the packages of the system it runs on: node scripts/package.mjs [--ui DIR] [--out DIR]
// On an Apple silicon Mac, "Recce Studio.app" (ad hoc signed) and a .dmg; on x86-64 Linux, a .deb
// and a .tar.gz.
import { execFileSync, spawnSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { MIN_MACOS, packed as isPacked, pythonVersion, tooNew, versionProblem } from './checks.mjs';
import { linuxPackages } from './linux.mjs';
import { EXECUTABLE } from './linux-files.mjs';
import { macPackages } from './mac.mjs';

const desktop = path.resolve(import.meta.dirname, '..');
const repo = path.resolve(desktop, '..', '..');
const NAME = 'Recce Studio';
const SYSTEMS = { 'darwin-arm64': 'macos-arm64', 'linux-x64': 'linux-x86_64' };

const { values } = parseArgs({ options: { ui: { type: 'string' }, out: { type: 'string' } } });
const ui = path.resolve(values.ui ?? path.join(repo, 'apps', 'studio', 'build'));
const out = path.resolve(values.out ?? path.join(repo, 'dist', 'desktop'));

const fail = (message) => {
  console.error(`package: ${message}`);
  process.exit(1);
};
const run = (program, args, options) => execFileSync(program, args, { stdio: 'inherit', ...options });

const platform = SYSTEMS[`${process.platform}-${process.arch}`];
if (!platform) fail('a package is built on an Apple silicon Mac or an x86-64 Linux machine');
const about = JSON.parse(readFileSync(path.join(desktop, 'package.json'), 'utf8'));
const differ = versionProblem(pythonVersion(readFileSync(path.join(repo, 'pyproject.toml'), 'utf8')), about.version);
if (differ) fail(differ);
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
  '--platform', platform, '--cache', path.join(out, '.cache')], { cwd: repo });

const said = Object.fromEntries(
  readFileSync(path.join(built, `platform-${platform}.env`), 'utf8').trim().split('\n').map((line) => line.split('='))
);
if (said.SKIPPED) fail(`no wheel for ${said.SKIPPED}`);
run('tar', ['-xzf', path.join(built, said.PYTHON), '-C', stage]);
run('tar', ['-xf', path.join(built, said.WHEELS), '-C', wheelDir]);
if (platform === 'macos-arm64') {
  const young = tooNew(readdirSync(wheelDir));
  if (young.length) fail(`these need a macOS newer than ${MIN_MACOS}: ${young.join(', ')}`);
}

const engine = path.join(stage, 'engine');
renameSync(path.join(stage, 'python'), engine);
const python = path.join(engine, 'bin', 'python3');
const pip = ['-I', '-B', '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--no-index', '--no-deps', '--no-compile'];
run(python, [...pip, '--require-hashes', '-r', path.join(built, said.REQUIREMENTS)], { cwd: wheelDir });
const recon = readdirSync(built).find((f) => f.startsWith('recon-') && f.endsWith('.whl'));
run(python, [...pip, path.join(built, recon)]);

// Which commit this is, as a node's and a server's build say it: About shows it and a pass records it.
const git = (...args) => execFileSync('git', args, { cwd: repo, encoding: 'utf8' }).trim();
const build = git('rev-parse', '--short=12', 'HEAD') + (git('status', '--porcelain', '--untracked-files=no') ? '-dirty' : '');
writeFileSync(path.join(engine, 'recce-build.json'), JSON.stringify({ build }));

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

// What travels with the app to say what is in it and on what terms.
const licences = path.join(stage, 'licenses');
run(python, ['-I', '-B', '-m', 'recon.licences', licences,
  '--studio', ui, '--electron', about.devDependencies.electron, '--version', about.version]);

const mac = process.platform === 'darwin';
const { packager } = await import('@electron/packager');
const reads = (what) => `Recce Studio reads photographs and videos from ${what} when you import them or keep a catalog there.`;
const [packed] = await packager({
  dir: desktop,
  out: path.join(stage, 'app'),
  name: NAME,
  platform: process.platform,
  arch: process.arch,
  electronVersion: about.devDependencies.electron,
  appVersion: about.version,
  asar: true,
  prune: true,
  ignore: (file) => !isPacked(file),
  ...(mac
    ? {
        appBundleId: 'net.recce.studio',
        appCategoryType: 'public.app-category.photography',
        icon: path.join(desktop, 'assets', 'icon.icns'),
        extendInfo: {
          LSMinimumSystemVersion: `${MIN_MACOS}.0`,
          NSDesktopFolderUsageDescription: reads('the Desktop folder'),
          NSDocumentsFolderUsageDescription: reads('the Documents folder'),
          NSDownloadsFolderUsageDescription: reads('the Downloads folder'),
          NSRemovableVolumesUsageDescription: reads('cards and external disks'),
          NSNetworkVolumesUsageDescription: reads('network drives'),
          NSLocalNetworkUsageDescription: 'Recce Studio talks to your phones, render servers and nodes on your network.'
        }
      }
    : { executableName: EXECUTABLE })
});

const bundle = mac ? path.join(packed, `${NAME}.app`) : packed;
const resources = mac ? path.join(bundle, 'Contents', 'Resources') : path.join(packed, 'resources');
// Copied here rather than as the packager's extra resources: the interpreter's links stay relative.
const put = (from, to) => cpSync(from, path.join(resources, to), { recursive: true, verbatimSymlinks: true });
put(engine, 'engine');
put(ui, 'studio-ui');
put(licences, 'licenses');
put(path.join(desktop, 'python', 'supervised.py'), path.join('launcher', 'supervised.py'));
// The package is passed on under the GPL (ADR-0047); Recce's own source stays MIT.
put(path.join(licences, 'COPYING'), 'COPYING');
put(path.join(repo, 'LICENSE'), 'LICENSE-MIT-recce-source.txt');
for (const file of ['LICENSE', 'LICENSES.chromium.html']) {
  put(path.join(packed, file), path.join('electron-licenses', file));
  // On Linux these lie at the top of what a person unpacks, where they read as the package's terms.
  if (!mac) rmSync(path.join(packed, file));
}
if (!mac) cpSync(path.join(licences, 'COPYING'), path.join(packed, 'COPYING'));

// What a stock Electron lets another program do with the app's own permissions is switched off, and
// the app's code is read only from the archive whose digest the packager recorded.
const { flipFuses, FuseV1Options, FuseVersion } = await import('@electron/fuses');
await flipFuses(mac ? bundle : path.join(bundle, EXECUTABLE), {
  version: FuseVersion.V1,
  [FuseV1Options.RunAsNode]: false,
  [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
  [FuseV1Options.EnableNodeCliInspectArguments]: false,
  [FuseV1Options.OnlyLoadAppFromAsar]: true,
  [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
  [FuseV1Options.EnableCookieEncryption]: true,
  [FuseV1Options.GrantFileProtocolExtraPrivileges]: false
});

const made = mac
  ? macPackages({ bundle, out, version: about.version })
  : linuxPackages({ bundle, out, stage, version: about.version, python, desktop });
rmSync(stage, { recursive: true, force: true });
console.log(`package: ${made.join(', ')}`);
