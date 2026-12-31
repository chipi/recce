// What the About and Licences pages decide apart from their markup (ADR-0047).
import type { About, LicenceFamily, LicencePart, ThisComputer } from './api.ts';

export const GUIDE = 'https://github.com/chipi/recce/tree/main/docs/guide';
export const SOURCE = 'https://github.com/chipi/recce';

const SYSTEMS: Record<string, string> = { Darwin: 'macOS' };
const COMPUTER: Record<ThisComputer['state'], string> = {
  off: 'not run by this Studio',
  starting: 'starting',
  ready: 'ready',
  failed: 'failed',
  other_node: 'another render node is installed'
};

/** What a bug report needs, as the page shows it and as "Copy details" copies it. */
export function versionRows(a: About): [string, string][] {
  return [
    ['Recce', a.version],
    // The packaged app notes no build id of its own: its version names it.
    ['Build', a.build ?? (a.packaged ? 'not noted' : 'none (a checkout)')],
    ['Runs', a.packaged ? 'the packaged app' : 'from source'],
    ['System', `${SYSTEMS[a.system] ?? a.system} ${a.release}, ${a.machine}`],
    ['Python', a.python],
    ['Phone API', `${a.api}, apps from ${a.min_app_api}`],
    ['Server and node here', COMPUTER[a.this_computer.state] ?? a.this_computer.state],
    ...a.programs.map((p): [string, string] => [p.title, p.version])
  ];
}

export function detailsText(a: About): string {
  return ['Recce Studio', ...versionRows(a).map(([label, value]) => `${label}: ${value}`)].join('\n');
}

export function filterParts(parts: LicencePart[], text: string): LicencePart[] {
  const q = text.trim().toLowerCase();
  return q ? parts.filter((p) => p.name.toLowerCase().includes(q) || p.licence.toLowerCase().includes(q)) : parts;
}

/** The parts by kind of terms, the kind that asks most first; `families` come least first. */
export function byKind(families: LicenceFamily[], parts: LicencePart[]): { family: LicenceFamily; parts: LicencePart[] }[] {
  return [...families]
    .reverse()
    .map((family) => ({
      family,
      parts: parts.filter((p) => p.family === family.name).sort((a, b) => a.name.localeCompare(b.name, 'en', { sensitivity: 'base' }))
    }))
    .filter((g) => g.parts.length);
}

export function countWords(shown: number, total: number): string {
  const noun = total === 1 ? 'part' : 'parts';
  return shown === total ? `${total} ${noun}` : `${shown} of ${total} ${noun}`;
}
