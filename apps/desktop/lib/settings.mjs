import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const settingsFile = (home) => path.join(home, 'desktop.json');

export function readSettings(home) {
  let kept = {};
  try {
    kept = JSON.parse(readFileSync(settingsFile(home), 'utf8'));
  } catch {
    // Absent or unreadable is the same as nothing chosen: every setting defaults to off.
  }
  return {
    phones: kept?.phones === true,
    updateFeed: feedUrl(kept?.updateFeed)
  };
}

export function writeSettings(home, changed) {
  let kept = {};
  try {
    kept = JSON.parse(readFileSync(settingsFile(home), 'utf8'));
  } catch {
    // Written anew.
  }
  mkdirSync(home, { recursive: true, mode: 0o700 });
  const part = `${settingsFile(home)}.part`;
  writeFileSync(part, JSON.stringify({ ...kept, ...changed }, null, 2), { mode: 0o600 });
  renameSync(part, settingsFile(home));
}

// An update replaces the app: never over a connection anyone on the way can rewrite.
export function feedUrl(value) {
  try {
    return new URL(value).protocol === 'https:' ? value : null;
  } catch {
    return null;
  }
}
