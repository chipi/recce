// Linux's part of package.mjs: a .deb for Ubuntu 24.04 and newer, and the same folder as a .tar.gz.
import { execFileSync } from 'node:child_process';
import { chmodSync, cpSync, lstatSync, mkdirSync, readdirSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { artifacts } from './checks.mjs';
import { appArmorProfile, debControl, debScripts, desktopEntry, EXECUTABLE, INSTALL_DIR, PACKAGE, sandboxScript } from './linux-files.mjs';

const run = (program, args, options) => execFileSync(program, args, { stdio: 'inherit', ...options });
const ICON_SIZES = [48, 128, 256, 512];
const README = `Recce Studio for Linux, x86-64, Ubuntu 24.04 or newer.

Install the .deb where the system takes one. This archive is for other distributions and is not
supported. After unpacking, set up Chromium's sandbox once:

    sudo ./install-sandbox.sh

and start ./${EXECUTABLE} with no argument. The system needs GTK 3, NSS, libgbm, ALSA, libEGL,
libGL, libgomp and libusb-1.0.
`;

// What the package manager's files and folders need: readable by all, writable by root alone.
function modes(folder) {
  chmodSync(folder, 0o755);
  for (const name of readdirSync(folder)) {
    const file = path.join(folder, name);
    const found = lstatSync(file);
    if (found.isSymbolicLink()) continue;
    if (found.isDirectory()) modes(file);
    else chmodSync(file, found.mode & 0o111 ? 0o755 : 0o644);
  }
}

function sizeKb(folder) {
  let bytes = 0;
  for (const name of readdirSync(folder, { recursive: true })) {
    const found = lstatSync(path.join(folder, name));
    if (found.isFile()) bytes += found.size;
  }
  return Math.ceil(bytes / 1024);
}

export function linuxPackages({ bundle, out, stage, version, python, desktop }) {
  const [deb, tar] = artifacts('linux', version);
  writeFileSync(path.join(bundle, 'resources', 'apparmor-profile'), appArmorProfile());
  modes(bundle);

  const root = path.join(stage, 'deb');
  const at = (file) => path.join(root, file);
  const folder = (file) => (mkdirSync(at(file), { recursive: true }), at(file));
  cpSync(bundle, at(INSTALL_DIR), { recursive: true, verbatimSymlinks: true });
  writeFileSync(path.join(folder('usr/share/applications'), `${PACKAGE}.desktop`), desktopEntry());
  for (const size of ICON_SIZES) {
    const to = path.join(folder(`usr/share/icons/hicolor/${size}x${size}/apps`), `${EXECUTABLE}.png`);
    run(python, ['-I', '-B', '-c', 'import sys; from PIL import Image; Image.open(sys.argv[1]).resize((int(sys.argv[3]),) * 2, Image.LANCZOS).save(sys.argv[2])',
      path.join(desktop, 'assets', 'icon.png'), to, String(size)]);
  }
  symlinkSync(`${INSTALL_DIR}/${EXECUTABLE}`, path.join(folder('usr/bin'), EXECUTABLE));
  const control = folder('DEBIAN');
  writeFileSync(path.join(control, 'control'), debControl({ version, installedKb: sizeKb(root) }));
  modes(root);
  for (const [name, text] of Object.entries(debScripts())) {
    writeFileSync(path.join(control, name), text);
    chmodSync(path.join(control, name), 0o755);
  }
  // The sandbox's helper where the system gives no namespaces: root's, set-user-id.
  chmodSync(at(`${INSTALL_DIR}/chrome-sandbox`), 0o4755);
  run('dpkg-deb', ['--root-owner-group', '-Zxz', '--build', root, path.join(out, deb)]);

  const name = tar.replace(/\.tar\.gz$/, '');
  const loose = path.join(stage, name);
  cpSync(bundle, loose, { recursive: true, verbatimSymlinks: true });
  writeFileSync(path.join(loose, 'install-sandbox.sh'), sandboxScript(), { mode: 0o755 });
  writeFileSync(path.join(loose, 'README.txt'), README, { mode: 0o644 });
  rmSync(path.join(out, tar), { force: true });
  run('tar', ['--owner=0', '--group=0', '--numeric-owner', '-czf', path.join(out, tar), '-C', stage, name]);
  return [path.join(out, deb), path.join(out, tar)];
}
