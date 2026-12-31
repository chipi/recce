// What the pages decide about the downloaded programs and this computer's own node, apart from
// their markup (ADR-0043, ADR-0044).
import { formatBytes } from './catalogs.ts';
import { chosenServer } from './servers.ts';
import type { NeededProgram, NodesView, Program, StageProgram, ThisComputer } from './api.ts';

/** The programs a refused pass waits for; null for every other refusal. */
export function neededBy(error: unknown): NeededProgram[] | null {
  const detail = (error as { detail?: { code?: string; programs?: NeededProgram[] } } | null)?.detail;
  return detail?.code === 'programs_needed' && detail.programs?.length ? detail.programs : null;
}

export function dialogTitle(needed: NeededProgram[]): string {
  return `Recce needs ${needed.map((p) => p.title).join(' and ')}`;
}

export const sizeWords = (p: Pick<NeededProgram, 'version' | 'size' | 'licence'>) => `Version ${p.version} · ${formatBytes(p.size)} · licence ${p.licence}`;

export function progressWords(d: NonNullable<Program['download']>): string {
  if (d.phase === 'downloading') return `Downloading ${formatBytes(d.done)} of ${formatBytes(d.total)}`;
  return { checking: 'Checking', installing: 'Installing', starting: 'Getting ready' }[d.phase];
}

/** 0 to 1; null where the step has no measure. */
export const progressShare = (d: NonNullable<Program['download']>) => (d.phase === 'downloading' && d.total ? d.done / d.total : null);

/** Where the needed programs stand: `done` once every one can be used. */
export function standing(needed: NeededProgram[], listed: Program[]) {
  const found = needed.map((n) => listed.find((p) => p.name === n.name)).filter((p): p is Program => !!p);
  const running = found.filter((p) => p.download);
  return {
    programs: found,
    running: running.length > 0,
    failed: found.filter((p) => !p.download && p.error),
    done: found.length === needed.length && found.every((p) => p.installed && !p.download)
  };
}

/** Takes the pass that waits out of `holder` and sends it. The dialog that asks is shown only while
    the holder has one, and its own `again` is read through the holder: taken after the holder is
    emptied it is gone, and the pass was never sent. */
export function sendWaiting(holder: { ask: { again: () => unknown } | null }): unknown {
  const ask = holder.ask;
  holder.ask = null;
  return ask?.again();
}

/** The names of the programs whose download is under way: what "Cancel" has to stop. */
export const downloading = (programs: Pick<Program, 'name' | 'download'>[]) => programs.filter((p) => p.download).map((p) => p.name);

/** A program's state in a word or two, for Settings. */
export function stateWords(p: Program): string {
  if (p.download) return progressWords(p.download);
  if (p.installed) return 'Installed';
  if (p.state === 'unavailable' || p.state === 'unsuitable') return 'Not available';
  return p.partial ? `Not installed · ${formatBytes(p.partial)} already here` : 'Not installed';
}

/** What a download would give a pass sent to the server named (else the default): empty for any
    server but this computer's. */
export function hereFor(view: NodesView | null, named: string | null | undefined): Record<string, StageProgram> {
  if (!view?.programs) return {};
  const { server } = chosenServer(view.servers, named);
  return server && server.id === view.this_computer?.server_id ? view.programs : {};
}

/** Whether this Studio computes on its own computer, so that no server or node is set up by hand. */
export const computesHere = (c: ThisComputer | null) => !!c && c.state !== 'off';

/** Whether this computer makes the models, or is about to: where it cannot, the setup still offers
    a server and nodes. */
export const makesModelsHere = (c: ThisComputer | null) => c?.state === 'starting' || c?.state === 'ready';

/** What is said of this computer; null where there is nothing to say (no local compute). */
export function computerWords(c: ThisComputer | null): { tone: 'info' | 'warn' | 'err'; text: string; action: 'retry' | 'enable' | null } | null {
  if (!c) return null;
  if (c.state === 'starting') return { tone: 'info', text: 'This computer is getting ready to make models.', action: null };
  if (c.state === 'ready') return { tone: 'info', text: 'This computer makes your models.', action: null };
  if (c.state === 'failed') {
    const why = (c.detail ?? '').replace(/^This computer cannot make models:\s*/, '');
    return { tone: 'err', text: `This computer cannot make models: ${why}`, action: 'retry' };
  }
  if (c.state === 'other_node') return { tone: 'warn', text: c.detail ?? 'Another render node is installed on this computer.', action: null };
  if (c.reason === 'other_server') return { tone: 'info', text: 'Another server is linked and makes the models: this computer does not compute.', action: 'enable' };
  if (c.reason === 'removed') return { tone: 'info', text: 'The link to this computer’s own server was removed: it does not compute.', action: 'enable' };
  if (c.reason === 'unsupported') return { tone: 'warn', text: 'This computer cannot make models: Recce does not compute on this system yet.', action: null };
  return null;
}
