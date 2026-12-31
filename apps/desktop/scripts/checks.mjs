export const MIN_MACOS = 15;

// The oldest macOS a wheel's file name allows; a wheel with several tags runs from the lowest.
export function wheelNeeds(filename) {
  const tags = [...filename.matchAll(/macosx_(\d+)_\d+_/g)].map(([, major]) => Number(major));
  return tags.length ? Math.min(...tags) : 0;
}

export const tooNew = (wheels, floor = MIN_MACOS) => wheels.filter((w) => wheelNeeds(w) > floor);

// What goes into app.asar, as the packager names it (a path from apps/desktop, '' for the folder
// itself). The app has no dependency at run time. Anything else, a key or an `.env` left lying
// there, stays out.
const PACKED = [/^$/, /^\/package\.json$/, /^\/main\.mjs$/, /^\/preload\.cjs$/, /^\/lib$/, /^\/lib\/[\w-]+\.mjs$/, /^\/assets$/,
  /^\/assets\/(icon\.png|trayTemplate(@2x)?\.png)$/];

export const packed = (file) => PACKED.some((allowed) => allowed.test(file));

export const SIGNING = {
  RECCE_SIGN_IDENTITY: 'the "Developer ID Application: ..." identity in the keychain',
  RECCE_NOTARY_KEY: 'the path of the App Store Connect API key (.p8)',
  RECCE_NOTARY_KEY_ID: 'that key’s ID',
  RECCE_NOTARY_ISSUER: 'the issuer ID'
};

export const missingSigning = (env) => Object.keys(SIGNING).filter((name) => !env[name]);

// Signing with "-" signs ad hoc under the hardened runtime, with nothing sent to Apple: what can be
// tried of signing without a certificate.
export function signingPlan(env) {
  const identity = env.RECCE_SIGN_IDENTITY;
  const rehearsal = identity === '-';
  return { identity, rehearsal, missing: rehearsal ? [] : missingSigning(env) };
}

// Ad hoc code has no team, so library validation would refuse the app's own libraries.
export function rehearsalEntitlements(plist) {
  const added = '<key>com.apple.security.cs.disable-library-validation</key>\n    <true/>';
  return plist.includes('<dict/>') ? plist.replace('<dict/>', `<dict>\n    ${added}\n  </dict>`) : plist.replace('</dict>', `  ${added}\n  </dict>`);
}

export function pythonVersion(pyproject) {
  const project = pyproject.split(/^\[/m).find((table) => table.startsWith('project]'));
  const found = project?.match(/^version = "([^"]+)"/m);
  if (!found) throw new Error('pyproject.toml has no version in [project]');
  return found[1];
}

export function versionProblem(python, electron) {
  if (python === electron) return null;
  return `pyproject.toml says version ${python} and apps/desktop/package.json says ${electron}: they are one release`;
}

export function artifacts(platform, version) {
  if (platform === 'darwin') return [`Recce-Studio-${version}-arm64.dmg`];
  return [`recce-studio_${version}_amd64.deb`, `recce-studio-${version}-linux-x86_64.tar.gz`];
}
