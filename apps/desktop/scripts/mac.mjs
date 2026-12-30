// The Mac's part of package.mjs, and the disk image sign.mjs makes again from the signed app.
import { execFileSync } from 'node:child_process';
import { mkdirSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { artifacts } from './checks.mjs';

const run = (program, args) => execFileSync(program, args, { stdio: 'inherit' });

const UNSIGNED = `Recce Studio is not yet signed with an Apple certificate.

1. Drag "Recce Studio" onto "Applications".
2. Open it. macOS says it could not verify it: choose "Done".
3. Open System Settings, "Privacy & Security", scroll to "Security" and choose "Open Anyway"
   beside Recce Studio. Confirm with your password, then choose "Open Anyway" again.

macOS asks this once.
`;

export function diskImage(app, dmg, { note } = {}) {
  const folder = `${dmg}.folder`;
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  run('ditto', [app, path.join(folder, path.basename(app))]);
  symlinkSync('/Applications', path.join(folder, 'Applications'));
  if (note) writeFileSync(path.join(folder, 'Read me first.txt'), note);
  rmSync(dmg, { force: true });
  run('hdiutil', ['create', '-quiet', '-volname', 'Recce Studio', '-srcfolder', folder, '-fs', 'HFS+', '-format', 'UDZO', dmg]);
  rmSync(folder, { recursive: true, force: true });
  return dmg;
}

export function macPackages({ bundle, out, version }) {
  // Ad hoc: enough to run here, and no more. Gatekeeper refuses it on another Mac until its person
  // says otherwise.
  run('codesign', ['--force', '--deep', '--sign', '-', bundle]);
  run('codesign', ['--verify', '--deep', '--strict', bundle]);
  const app = path.join(out, path.basename(bundle));
  rmSync(app, { recursive: true, force: true });
  renameSync(bundle, app);
  const [dmg] = artifacts('darwin', version);
  return [app, diskImage(app, path.join(out, dmg), { note: UNSIGNED })];
}
