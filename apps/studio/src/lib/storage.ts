// What Settings' storage rows and the move dialog compute (ADR-0004, ADR-0006), as plain
// functions tested under node.
import type { Disk, Location, LocationKind, Move, MoveCheck, StagingItem } from './api.ts';
import { request } from './api.ts';
import { formatBytes } from './catalogs.ts';

export const KINDS: { id: LocationKind; label: string }[] = [
  { id: 'catalog', label: 'Catalog' },
  { id: 'originals', label: 'Photographs' },
  { id: 'results', label: 'Results' },
  { id: 'caches', label: 'Caches' }
];

export const kindLabel = (kind: LocationKind) => KINDS.find((k) => k.id === kind)!.label;

/** The row's disk and where it is, in words: the bar and its colour are never the only signal. */
export function whereText(row: Location): string {
  const name = row.disk_name === '/' ? 'system disk' : row.disk_name;
  return name ? `${name} · ${stateText(row)}` : stateText(row);
}

function stateText(row: Location): string {
  if (row.state === 'missing') return 'not connected';
  if (row.state === 'moved') return `belongs to a catalog that was at ${row.owner}`;
  if (row.state === 'copy') return 'only read: this catalog is a copy';
  const disk = row.local === null ? 'disk of unknown kind' : row.local ? 'local disk' : 'network';
  return row.state === 'read_only' ? `${disk}, read only` : disk;
}

export function actionFor(row: Location): 'change' | 'confirm' | null {
  if (row.state === 'moved') return 'confirm';
  return row.state === 'ok' ? 'change' : null;
}

/** "41 GB free of 2 TB, 98% used", with "nearly full" said past 90%. */
export function roomText(disk: Disk): string {
  const used = disk.total_bytes > 0 ? Math.round((1 - disk.free_bytes / disk.total_bytes) * 100) : 0;
  const full = used > 90 ? ', nearly full' : '';
  return `${formatBytes(disk.free_bytes)} free of ${formatBytes(disk.total_bytes)}, ${used}% used${full}`;
}

const many = (n: number, word: string) => `${n.toLocaleString('en-US')} ${n === 1 ? word : `${word}s`}`;

export function checkText(check: MoveCheck, to: string): string {
  if (check.refused) return check.refused;
  const folder = to.split(/[/\\]/).filter(Boolean).pop();
  const named = to.startsWith('/') && folder ? `“${folder}”` : to;
  if (check.mode === 'rename') return `Moves ${many(check.files, 'file')} to ${named}, on the same disk: nothing is copied.`;
  const free = check.free_bytes === null ? '' : `; ${formatBytes(check.free_bytes)} free there`;
  return `Copies ${formatBytes(check.bytes)} · ${many(check.files, 'file')} to ${named}${free}.`;
}

const PHASES: Record<Move['phase'] | 'abandoned', string> = {
  abandoned: 'Given up on a disk',
  planned: 'Getting ready',
  copying: 'Copying',
  verifying: 'Reading back the copy',
  renaming: 'Moving',
  switching: 'Switching to the new place',
  switched: 'Switching to the new place',
  removing: 'Removing the old copy',
  done: 'Done',
  cancelled: 'Cancelled: nothing changed',
  failed: 'Stopped'
};

export const phaseText = (move: Move) => (!move.running && !isOver(move) ? `Interrupted while: ${PHASES[move.phase].toLowerCase()}` : PHASES[move.phase]);

/** Over: nothing to resume or discard. A failed move stays open unless it was rolled back. */
export function isOver(move: Move): boolean {
  if (move.running) return false;
  return ['done', 'cancelled', 'abandoned'].includes(move.phase) || move.rolled_back === true;
}

const BEFORE_SWITCH: Move['phase'][] = ['planned', 'copying', 'verifying', 'renaming'];

export const canCancel = (move: Move) => move.running && BEFORE_SWITCH.includes(move.phase);
/** After the switch the new place is in use: only finishing is left. */
export const canDiscard = (move: StuckMove) =>
  !move.running &&
  !isOver(move) &&
  (move.actions ? move.actions.includes('discard') : !move.switched && move.phase !== 'switched' && move.phase !== 'removing');
export const canResume = (move: StuckMove) => !move.running && !isOver(move) && (move.actions?.includes('resume') ?? true);

export function progressShare(move: Move): number {
  if (move.phase === 'verifying' || move.phase === 'removing') {
    return move.files_total ? Math.min(1, move.files_done / move.files_total) : 0;
  }
  return move.bytes_total ? Math.min(1, move.bytes_done / move.bytes_total) : 0;
}

export function progressText(move: Move): string {
  const files = `${move.files_done.toLocaleString('en-US')} of ${many(move.files_total, 'file')}`;
  const late = (move as StuckMove).late_files;
  const since = late ? `, and ${many(late, 'file')} made since` : '';
  return `${files} · ${formatBytes(move.bytes_done)} of ${formatBytes(move.bytes_total)}${since}`;
}

export function timeLeft(seconds: number | null): string {
  if (seconds === null) return '';
  if (seconds < 60) return 'under a minute left';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `about ${minutes} min left`;
  return `about ${Math.floor(minutes / 60)} h ${minutes % 60} min left`;
}

/** The mark beside a catalog's name while a move of it is not over. */
export function moveMark(move: Move | null | undefined): 'moving' | 'move interrupted' | '' {
  if (!move) return '';
  return move.running ? 'moving' : 'move interrupted';
}

const STAGED: Record<StagingItem['kind'], string> = {
  upload: 'Upload that never finished',
  unimported: 'Photographs that were not imported',
  pending: 'An import that did not finish',
  video: 'Frames of a video',
  export: 'Old export',
  leftover: 'Unfinished import or new project'
};

/** What "Clear" may remove: an unfinished import is finished, never cleared. */
export const clearable = (items: StagingItem[]) => items.filter((i) => i.kind !== 'pending');

export const stagingText = (item: StagingItem) => STAGED[item.kind];

export function newFolderError(name: string): string {
  const n = name.trim();
  if (n.startsWith('.')) return 'A name cannot begin with a dot.';
  return /[/\\]/.test(n) ? 'One folder name, without slashes.' : '';
}

export function totalText(items: StagingItem[]): string {
  return `${many(items.length, 'item')}, ${formatBytes(items.reduce((sum, i) => sum + i.bytes, 0))}`;
}

// A move that cannot finish (ADR-0006).

type Count = { files: number; bytes: number };
type Named = { count: number; files: string[] };
export type Abandoned = {
  disk: string;
  kept_old: Count;
  on_missing: Count;
  only_there: Named;
  not_taken: Named;
  unlisted: boolean;
  /** Given up before the switch: the catalog still looks for its files in the old place. */
  unswitched?: boolean;
};
export type StuckMove = Move & {
  /** The pointer names the new place: it cannot be discarded. */
  switched?: boolean;
  missing?: string[];
  leftover?: string | null;
  late_files?: number;
  abandoned?: Abandoned | null;
  /** What the Studio would accept now. */
  actions?: ('cancel' | 'resume' | 'discard' | 'abandon')[];
};
export type OldCopies = {
  move: string;
  kind: LocationKind;
  disk: string;
  cause: 'abandoned' | 'discarded' | 'kept';
  /** False: a file that differs from what was copied, or cannot be accounted for. */
  removable: boolean;
  files: number;
  bytes: number;
  paths: string[];
};

export const canAbandon = (move: StuckMove) =>
  !move.running && !isOver(move) && !!move.missing?.length && (move.actions ? move.actions.includes('abandon') : !!move.switched);

export function missingText(move: StuckMove, disk: string): string {
  if (!move.switched) {
    const then = canDiscard(move) ? 'Discard puts things back as before.' : 'Connect it to go on, or to put things back.';
    return `${disk} is not connected. Nothing has switched yet. ${then}`;
  }
  return `${disk} is not connected. The move has already switched to the new place, so it cannot be discarded.`;
}

/** What giving a disk up left, in sentences; the names are listed beside them. */
export function abandonedText(a: Abandoned): string[] {
  const size = (c: Count) => `${many(c.files, 'file')}, ${formatBytes(c.bytes)}`;
  const out = ['Nothing was deleted.'];
  if (a.unswitched) out.push('Nothing had switched: the catalog still looks for these files where they were.');
  if (a.kept_old.files) out.push(`Old copies not removed: ${size(a.kept_old)}.`);
  if (a.on_missing.files) out.push(`Old copies that may still be on ${a.disk}: ${size(a.on_missing)}.`);
  if (a.only_there.count) out.push(`Only on the missing disk, and lost unless it returns: ${many(a.only_there.count, 'file')}.`);
  if (a.not_taken.count) out.push(`Made since the move began and still in the old place: ${many(a.not_taken.count, 'file')}.`);
  if (a.unlisted) out.push('Files made on the missing disk since the move began cannot be listed.');
  return out;
}

const LEFT: Record<OldCopies['cause'], string> = {
  abandoned: 'Old copies left from an abandoned move on',
  discarded: 'Copies a discarded move left on',
  kept: 'Files a move left as they were, from'
};

export const oldCopiesText = (item: OldCopies) => `${LEFT[item.cause]} ${item.disk}: ${many(item.files, 'file')}, ${formatBytes(item.bytes)}`;

export const fileName = (path: string) => path.split(/[/\\]/).pop() ?? path;

const post = <T>(path: string, body?: unknown) => request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });
const id = encodeURIComponent;

export const stuck = {
  abandon: (move: string, confirm: string, disk: string) => post<StuckMove>(`/moves/${id(move)}/abandon`, { confirm, disk }),
  oldCopies: (catalog: string) => request<{ items: OldCopies[] }>(`/catalogs/${id(catalog)}/old-copies`),
  removeOld: (move: string, confirm: string) =>
    post<{ removed: number; bytes: number; kept: number }>(`/moves/${id(move)}/old-copies/remove`, { confirm }),
  keepOld: (move: string) => post<unknown>(`/moves/${id(move)}/old-copies/keep`),
  removeLeftover: (catalog: string, path: string, confirm: string) => post<unknown>(`/catalogs/${id(catalog)}/leftover`, { path, confirm })
};
