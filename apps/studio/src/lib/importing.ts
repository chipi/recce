// What the Import page says about an import, apart from its markup.
import type { ImportCounts, VideoRead } from './api.ts';
import { formatBytes } from './catalogs.ts';

export type Tone = 'ok' | 'dim' | 'warn' | 'err';
export type Part = { id: 'stored' | 'duplicates' | 'unreadable' | 'failed'; label: string; n: number; tone: Tone };

const PARTS: { id: Part['id']; label: string; tone: Tone }[] = [
  { id: 'stored', label: 'stored', tone: 'ok' },
  { id: 'duplicates', label: 'duplicates skipped', tone: 'dim' },
  { id: 'unreadable', label: 'unreadable', tone: 'warn' },
  { id: 'failed', label: 'failed', tone: 'err' }
];

/** The result line; empty until the run's outcome is written. A zero raises no alarm. */
export function resultParts(c: ImportCounts): Part[] {
  if (c.stored === undefined) return [];
  return PARTS.map((p) => {
    const n = c[p.id] ?? 0;
    return { ...p, n, tone: n ? p.tone : 'dim' };
  });
}

/** The names the engine listed, and how many it counted beyond them. */
export function listed(count = 0, names: string[] = []) {
  return { names, more: Math.max(0, count - names.length) };
}

/** One import's runs added up; `not_imported` and `unreadable_folders` sit on its first run only. */
export function sumImports(all: ImportCounts[]): ImportCounts {
  const done = all.filter((c) => c.stored !== undefined);
  const add = (k: 'found' | 'stored' | 'duplicates' | 'unreadable' | 'failed' | 'not_imported' | 'unreadable_folders', from = all) =>
    from.reduce((n, c) => n + (c[k] ?? 0), 0);
  const out: ImportCounts = {
    found: add('found'),
    not_imported: add('not_imported'),
    unreadable_folders: add('unreadable_folders'),
    unreadable_names: all.flatMap((c) => c.unreadable_names ?? []),
    failed_names: all.flatMap((c) => c.failed_names ?? []),
    not_imported_files: all.flatMap((c) => c.not_imported_files ?? []),
    broken_off: all.find((c) => c.broken_off)?.broken_off,
    kept_in: all.find((c) => c.kept_in)?.kept_in
  };
  if (done.length) Object.assign(out, { stored: add('stored'), duplicates: add('duplicates'), unreadable: add('unreadable'), failed: add('failed') });
  return out;
}

/** An import that did not start. A running one is not a failure: it ends by itself. */
export function importError(status: number | undefined, message: string): { busy: boolean; text: string } {
  // 503 is also a catalog whose folder is not there, which waiting does not end.
  if (status === 503 && message.includes('already running')) return { busy: true, text: 'Busy: try again when it ends. An import is already running for this project.' };
  return { busy: false, text: `The import did not start: ${message}` };
}

const VIDEO_STATE: Record<VideoRead['state'], string> = {
  waiting: 'waiting',
  copying: 'copying into the project',
  reading: 'taking frames',
  storing: 'storing frames',
  done: 'done',
  done_short: 'done, but it ends early',
  cancelled: 'stopped',
  refused: 'not imported',
  failed: 'failed'
};

/** What became of a video, or is becoming of it, in words. */
export function videoWords(v: VideoRead) {
  const s = v.settings;
  return {
    state: VIDEO_STATE[v.state],
    kept: v.looked ? `${v.kept} ${v.kept === 1 ? 'frame' : 'frames'} kept of ${v.looked} looked at` : '',
    settings: `${s.frames_per_second} a second, at most ${s.max_frames}`,
    defaults: v.defaults ? 'The workflow has Extract frames off, so the default settings were used.' : '',
    reason: v.reason ?? ''
  };
}

/** Whether there is still a video to stop. */
export const readingVideo = (runs: (ImportCounts | undefined)[]) => runs.some((c) => c?.video && ['waiting', 'copying', 'reading', 'storing'].includes(c.video.state));

/** "Could not be read: 3 files, 12 MB". */
export function setAsideText(v: { count: number; bytes: number }) {
  return `Could not be read: ${v.count} ${v.count === 1 ? 'file' : 'files'}, ${formatBytes(v.bytes)}`;
}

type Taken = { captured?: { from: string; to: string }; undated?: boolean };

/** Why one import's photographs went into a new run after the run `before`; empty for the first. */
export function whyRun(run: Taken, before?: Taken) {
  if (!before) return '';
  if (run.undated) return 'No capture time, so a run of their own.';
  if (!run.captured || !before.captured) return '';
  // Camera clocks have no zone; only the difference is read.
  const minutes = Math.round((Date.parse(`${run.captured.from}Z`) - Date.parse(`${before.captured.to}Z`)) / 60000);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor(minutes / 60);
  const span = days ? `${days} ${days === 1 ? 'day' : 'days'}` : hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
  return `Began ${span} after the run before ended.`;
}

export const RUN_RULE =
  'Each import makes its own runs, split by capture time: a break of more than 30 minutes starts a new run, and photographs with no capture time make one of their own.';

/** The rule, where a list holds more than one imported run; else nothing. */
export const runsNote = (runs: Taken[]) => (runs.filter((r) => r.captured || r.undated).length > 1 ? RUN_RULE : '');
