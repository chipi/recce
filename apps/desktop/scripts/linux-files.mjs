// What the Linux packages hold besides the app itself.
export const PACKAGE = 'recce-studio';
export const EXECUTABLE = 'recce-studio';
export const INSTALL_DIR = '/opt/recce-studio';

// Ubuntu 24.04's names, with the older one where 24.04 renamed a package: what Electron, the
// Python wheels and the downloaded OpenMVS load from the system. glibc 2.38 is OpenMVS's.
export const DEPENDS = [
  'libc6 (>= 2.38)', 'libasound2t64 | libasound2', 'libatk-bridge2.0-0t64 | libatk-bridge2.0-0', 'libatk1.0-0t64 | libatk1.0-0',
  'libatspi2.0-0t64 | libatspi2.0-0', 'libcairo2', 'libcups2t64 | libcups2', 'libdbus-1-3', 'libdrm2', 'libegl1', 'libexpat1', 'libgbm1',
  'libgl1', 'libglib2.0-0t64 | libglib2.0-0', 'libgomp1', 'libgtk-3-0t64 | libgtk-3-0', 'libnspr4', 'libnss3', 'libpango-1.0-0', 'libudev1', 'libusb-1.0-0',
  'libx11-6', 'libxcb1', 'libxcomposite1', 'libxdamage1', 'libxext6', 'libxfixes3', 'libxkbcommon0', 'libxrandr2', 'xdg-utils'
];
const RECOMMENDS = ['ca-certificates', 'libayatana-appindicator3-1', 'libnotify4'];

export const debControl = ({ version, installedKb }) => `Package: ${PACKAGE}
Version: ${version}
Architecture: amd64
Maintainer: Recce project
Homepage: https://github.com/chipi/recce
Section: graphics
Priority: optional
Installed-Size: ${installedKb}
Depends: ${DEPENDS.join(', ')}
Recommends: ${RECOMMENDS.join(', ')}
Description: Recce Studio, 3D models from photographs
 Turns photographs into camera poses, point clouds and meshes on this computer, and says what it
 knows and what it does not.
`;

export const desktopEntry = () => `[Desktop Entry]
Type=Application
Name=Recce Studio
Comment=3D models from photographs
Exec=${INSTALL_DIR}/${EXECUTABLE}
Icon=${EXECUTABLE}
Terminal=false
Categories=Graphics;Photography;
StartupWMClass=${EXECUTABLE}
`;

// Ubuntu 24.04 lets only a program with a profile make the namespaces Chromium's sandbox is made of.
export const appArmorProfile = () => `abi <abi/4.0>,
include <tunables/global>

profile ${EXECUTABLE} ${INSTALL_DIR}/${EXECUTABLE} flags=(unconfined) {
  userns,
  include if exists <local/${EXECUTABLE}>
}
`;

export const debScripts = () => ({
  postinst: `#!/bin/sh
set -e
# Only an AppArmor that knows the rule is given it: an older one would fail to load every profile.
if [ -e /etc/apparmor.d/abi/4.0 ]; then
  cp ${INSTALL_DIR}/resources/apparmor-profile /etc/apparmor.d/${PACKAGE}
  if command -v apparmor_parser >/dev/null 2>&1 && command -v aa-enabled >/dev/null 2>&1 && aa-enabled --quiet; then
    apparmor_parser --replace --write-cache /etc/apparmor.d/${PACKAGE} || echo "${PACKAGE}: the AppArmor profile was not loaded; it is at the next start of the system" >&2
  fi
fi
`,
  postrm: `#!/bin/sh
set -e
if [ "$1" = remove ] || [ "$1" = purge ]; then
  if [ -e /etc/apparmor.d/${PACKAGE} ] && command -v apparmor_parser >/dev/null 2>&1; then
    apparmor_parser --remove /etc/apparmor.d/${PACKAGE} >/dev/null 2>&1 || true
  fi
  rm -f /etc/apparmor.d/${PACKAGE}
fi
`
});

// For the archive, which no package manager installs: the same two things, by the person's sudo.
export const sandboxScript = () => `#!/bin/sh
# Sets up Chromium's sandbox for this folder. Run once, with sudo, after unpacking.
set -e
here=$(cd "$(dirname "$0")" && pwd)
[ "$(id -u)" = 0 ] || { echo "run it with sudo: sudo $0" >&2; exit 1; }
chown root:root "$here/chrome-sandbox"
chmod 4755 "$here/chrome-sandbox"
if [ -e /etc/apparmor.d/abi/4.0 ] && command -v apparmor_parser >/dev/null 2>&1 && command -v aa-enabled >/dev/null 2>&1 && aa-enabled --quiet; then
  sed "s|${INSTALL_DIR}|$here|; s|profile ${EXECUTABLE} |profile ${EXECUTABLE}-unpacked |" "$here/resources/apparmor-profile" > /etc/apparmor.d/${PACKAGE}-unpacked
  apparmor_parser --replace --write-cache /etc/apparmor.d/${PACKAGE}-unpacked
fi
echo "done: start $here/${EXECUTABLE}"
`;
