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

function systemLine(a: About): string {
  const name = [SYSTEMS[a.system] ?? a.system, a.release].filter(Boolean).join(' ');
  return [name, a.kernel && `kernel ${a.kernel}`, a.machine].filter(Boolean).join(', ');
}

/** What a bug report needs, as the page shows it and as "Copy details" copies it. */
export function versionRows(a: About): [string, string][] {
  return [
    ['Recce', a.version],
    // A built copy notes no build id of its own: its version names it.
    ['Build', a.build ?? (a.packaged || a.installed ? 'not noted' : 'none (a checkout)')],
    ['Runs', a.packaged ? 'the packaged app' : a.installed ? 'an installation' : 'from source'],
    ['System', systemLine(a)],
    ['Python', a.python],
    ['Phone API', `${a.api}, apps from ${a.min_app_api}`],
    ['Server and node here', COMPUTER[a.this_computer.state] ?? a.this_computer.state],
    ...a.programs.map((p): [string, string] => [p.title, p.version])
  ];
}

/** The terms this copy is passed on under, as its build wrote them. */
export function termsLine(a: About): string {
  const { package: under, source } = a.licence;
  return under
    ? `This copy is passed on under ${under}; the source is ${source}.`
    : `The desktop app is passed on under GPL-3.0-or-later; the source is ${source}.`;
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
