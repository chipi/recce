// What the backup of a catalog says (ADR-0040), as plain functions tested under node.
import { formatBytes } from './catalogs.ts';

export type BackupChoice = 'everything' | 'lean';

export interface BackupContents {
  projects: number;
  photographs: number;
  everything: { bytes: number };
  lean: { bytes: number };
}

export interface BackupLast {
  at: string;
  lean: boolean;
  bytes: number;
  projects: number;
  photographs: number;
  missing: number;
  damaged: number;
  left_out: number;
  named: string[];
  more: number;
}

export interface BackupStatus {
  last: BackupLast | null;
  running: { sent: number; total: number } | null;
  ended: { times: number; whole: boolean } | null;
}

export interface Brought {
  projects: { folder: string; name: string; state: 'imported' | 'already_there' | 'refused'; detail: string }[];
  settings: number;
}

const count = (n: number, one: string) => `${n.toLocaleString('en-US')} ${one}${n === 1 ? '' : 's'}`;

export function lastWords(last: BackupLast | null, now = new Date()): string {
  if (!last) return 'Last backup: Never';
  const days = Math.floor((now.getTime() - Date.parse(last.at)) / 86_400_000);
  return `Last backup: ${days < 1 ? 'today' : `${count(days, 'day')} ago`}`;
}

export const holdsWords = (projects: number, photographs: number) => `${count(projects, 'project')}, ${count(photographs, 'photograph')}.`;

export const sentWords = (sent: number, total: number) =>
  total ? `Writing the backup: ${formatBytes(sent)} of about ${formatBytes(total)}` : 'Writing the backup…';

export const endedWords = (last: BackupLast) =>
  `The backup is written: ${formatBytes(last.bytes)}, ${count(last.projects, 'project')}, ${count(last.photographs, 'photograph')}.`;

export function problemWords(last: BackupLast): string {
  const were = (n: number, what: string) => (n ? `${count(n, 'file')} ${n === 1 ? 'was' : 'were'} ${what}.` : '');
  const left = last.left_out ? `${count(last.left_out, 'thing')} ${last.left_out === 1 ? 'was' : 'were'} left out.` : '';
  return [were(last.missing, 'missing'), were(last.damaged, 'damaged'), left].filter(Boolean).join(' ');
}

export function broughtLines(found: Brought): string[] {
  const named = (state: string) => found.projects.filter((p) => p.state === state);
  const imported = named('imported').map((p) => p.name);
  const there = named('already_there').map((p) => p.name);
  const refused = named('refused').map((p) => `${p.name} (${p.detail})`);
  const lines = [
    imported.length ? `Imported: ${imported.join(', ')}.` : '',
    there.length ? `Already in this catalog, left as they are: ${there.join(', ')}.` : '',
    refused.length ? `Not imported: ${refused.join('; ')}.` : '',
    found.settings ? `Workflows and presets brought in: ${found.settings}.` : ''
  ].filter(Boolean);
  return found.projects.length ? lines : ['The backup holds no project.', ...lines];
}
