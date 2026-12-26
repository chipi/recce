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
