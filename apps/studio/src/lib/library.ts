// What the Library decides apart from its markup: the wire shapes, the query a filter makes, the
// selection, and which rows and pages a scroll position needs.

export type Flag = 'rejected' | null;
export type FlagFilter = 'all' | 'picks' | 'rejected';
export type Sort = 'taken' | 'name' | 'run' | 'why';
export type Filter = { run: string | null; flag: FlagFilter; attention: boolean; unplaced: boolean; q: string; sort: Sort };
export type PhotoKey = { run_id: string; photo_id: string };

export type PhotoRow = PhotoKey & {
  name: string;
  taken: string | null;
  width: number;
  height: number;
  raw: boolean;
  bytes: number;
  flag: Flag;
  held: string | null;
  status: string | null;
  has_depth: boolean;
  /** Whether the latest full pass placed it; null when the pass was not given it. */
  placed?: boolean | null;
  /** Why the latest full pass did not place it, in one sentence. */
  said?: string;
  /** Placed by that pass with relaxed thresholds: its position is less certain. */
  relaxed?: boolean;
  /** Why a person should look at it: a damaged file (of any of its files) before a held one. */
  attention: string | null;
  /** Set while the import's mark keeps it out of full passes. */
  left_out?: 'no_camera_data' | null;
  /** The forgotten folder its image was on: it is shown greyed. */
  missing_from?: string;
  thumb: string;
  thumb_large: string;
  /** How far the thumbnail is turned, clockwise, to stand up: a phone's pixels are as its sensor read them. */
  turn?: number;
};
export type Counts = { all: number; rejected: number; held: number; damaged: number };
export type LibraryRun = { run_id: string; label: string; photos: number; rejected: number; started_at: string | null };
/** The numbers beside the filters, for the run and search chosen. */
export type Filtered = { all: number; rejected: number; picks: number; attention: number };
export type PhotoList = { total: number; counts: Counts; filtered: Filtered; unplaced?: number | null; runs: LibraryRun[]; photos: PhotoRow[] };
export type FileInfo = {
  camera?: string | null;
  lens?: string | null;
  focal_mm?: number | null;
  aperture?: number | null;
  iso?: number | null;
  shutter?: string | null;
  megapixels?: number | null;
  format?: string | null;
};
export type PhotoDetail = PhotoRow & {
  /** The file's facts; empty when the file cannot be read. */
  info: FileInfo;
  inventory?: { role: string; status: string; sha256?: string | null; bytes?: number | null; at?: string }[];
  preview?: { state: 'placed' | 'confirmed' | 'held' | null; reason?: string } | null;
};
export type Select = { run?: string; flag?: 'rejected' | 'none'; status?: 'attention' | 'unplaced'; q?: string };
export type FlagBody = { flag: Flag } & ({ photos: PhotoKey[] } | { select: Select });
export type TrashBatch = { id: string; at: string; photos: number; bytes: number };

export const PAGE = 200;
export const MAX_PAGE = 1000;
export const NO_FILTER: Filter = { run: null, flag: 'all', attention: false, unplaced: false, q: '', sort: 'taken' };

export const keyOf = (p: PhotoKey) => `${p.run_id}/${p.photo_id}`;
/** Run ids hold no slash; a photograph's id is the rest. */
export function fromKey(key: string): PhotoKey {
  const at = key.indexOf('/');
  return { run_id: key.slice(0, at), photo_id: key.slice(at + 1) };
}

/** What the filter narrows to, as the `select` form of a change takes it. */
export function selectOf(f: Filter): Select {
  const out: Select = {};
  if (f.run) out.run = f.run;
  if (f.flag !== 'all') out.flag = f.flag === 'rejected' ? 'rejected' : 'none';
  if (f.attention) out.status = 'attention';
  else if (f.unplaced) out.status = 'unplaced';
  if (f.q.trim()) out.q = f.q.trim();
  return out;
}

export function photoQuery(f: Filter, offset = 0, limit = PAGE): string {
  return new URLSearchParams({ ...selectOf(f), offset: String(offset), limit: String(limit), sort: f.sort }).toString();
}

/** The filter after a change. The reason is a sort of the "Not placed" list alone. */
export function nextFilter(f: Filter, change: Partial<Filter>): Filter {
  const next = { ...f, ...change };
  return next.sort === 'why' && !next.unplaced ? { ...next, sort: 'taken' } : next;
}

/** The longest sentence said of a photograph that was not placed (recon.photo_reason). */
const LONGEST_SAID = 'Belongs to a separate piece that did not join'.length;

/** The room under a cell this wide for that sentence, wrapped and never cut off: 11 px type is
    at most 6.5 px a character, and wrapping at words can cost one line more. */
export const saidHeight = (cell: number) => (Math.ceil(LONGEST_SAID / Math.max(1, Math.floor(cell / 6.5))) + 1) * 14;

export const filtered = (f: Filter) => !!f.run || f.flag !== 'all' || f.attention || f.unplaced || !!f.q.trim();

/** Held by the preview rather than damaged on disk: the milder of the two badges. */
export const heldOnly = (p: PhotoRow) => !!p.attention?.startsWith('held: ') || !!p.attention?.startsWith('left out: ');

/** A cell's badges in words, for the ones who do not see it. */
export function describe(p: PhotoRow): string {
  return [p.name, p.flag === 'rejected' && 'rejected', p.raw && 'RAW', p.has_depth && 'has depth', p.placed === false && 'not placed by the full pass', p.said, p.relaxed && 'placed with relaxed thresholds', p.attention].filter(Boolean).join(', ');
}

// Selection. `all` is everything the filter shows, loaded or not.

export type Selection = { all: boolean; keys: ReadonlySet<string> };
export const NONE: Selection = { all: false, keys: new Set() };

export const selectedCount = (s: Selection, total: number) => (s.all ? total : s.keys.size);
export const isSelected = (s: Selection, key: string) => s.all || s.keys.has(key);
export const selectOnly = (key: string): Selection => ({ all: false, keys: new Set([key]) });

export function toggle(s: Selection, key: string): Selection {
  const keys = new Set(s.keys);
  if (!keys.delete(key)) keys.add(key);
  return { all: false, keys };
}

/** The indexes from the anchor to the one clicked, in either direction. */
export function range(anchor: number, to: number): [number, number] {
  return anchor <= to ? [anchor, to] : [to, anchor];
}

export function withKeys(base: Selection, keys: Iterable<string>): Selection {
  return { all: false, keys: new Set([...base.keys, ...keys]) };
}

// The virtual grid.

export type Layout = { cols: number; cell: number; row: number; gap: number };

export function layout(width: number, size: number, gap: number, caption = 0): Layout {
  const cols = Math.max(1, Math.floor((width + gap) / (size + gap)));
  const cell = Math.max(1, Math.floor((width - gap * (cols - 1)) / cols));
  return { cols, cell, row: cell + caption + gap, gap };
}

export const gridHeight = (total: number, l: Layout) => (total ? Math.ceil(total / l.cols) * l.row - l.gap : 0);
export const cellAt = (index: number, l: Layout) => ({ x: (index % l.cols) * (l.cell + l.gap), y: Math.floor(index / l.cols) * l.row });

/** The indexes to render, [first, end): what a scroll position shows and a margin of rows. */
export function visible(scrollTop: number, height: number, total: number, l: Layout, margin = 3): [number, number] {
  if (!total) return [0, 0];
  const top = Math.max(0, Math.floor(scrollTop / l.row) - margin);
  const bottom = Math.ceil((scrollTop + height) / l.row) + margin;
  const first = Math.min(top * l.cols, Math.floor((total - 1) / l.cols) * l.cols);
  return [first, Math.min(total, bottom * l.cols)];
}

/** The pages that hold the indexes [first, end), and the one beyond when the end is near. */
export function pagesFor(first: number, end: number, total: number, size = PAGE): number[] {
  if (end <= first) return [];
  const from = Math.floor(Math.max(0, first - size / 4) / size);
  const to = Math.floor((Math.min(total, end + size / 4) - 1) / size);
  return Array.from({ length: to - from + 1 }, (_, i) => from + i);
}

/** Where a key takes the focus cell; null when it is not a movement. */
export function move(key: string, at: number, total: number, cols: number, pageRows: number): number | null {
  const step: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols, PageUp: -cols * pageRows, PageDown: cols * pageRows };
  if (key === 'Home') return 0;
  if (key === 'End') return total - 1;
  if (!(key in step)) return null;
  const to = at + step[key];
  if (to < 0) return key === 'PageUp' ? at % cols : at;
  if (to >= total) return key === 'ArrowDown' || key === 'PageDown' ? (Math.floor(at / cols) === Math.floor((total - 1) / cols) ? at : total - 1) : at;
  return to;
}

/** The numbers after `rows`, all of them in the list, change to `flag`, before the server has answered. */
export function reflag({ counts, runs, filtered }: { counts: Counts; runs: LibraryRun[]; filtered: Filtered }, rows: PhotoKey[], flag: Flag) {
  const sign = flag === 'rejected' ? 1 : -1;
  const by = new Map<string, number>();
  for (const r of rows) by.set(r.run_id, (by.get(r.run_id) ?? 0) + 1);
  const moved = (n: number, by: number, most: number) => Math.min(most, Math.max(0, n + by));
  return {
    counts: { ...counts, rejected: moved(counts.rejected, sign * rows.length, counts.all) },
    runs: runs.map((r) => ({ ...r, rejected: moved(r.rejected, sign * (by.get(r.run_id) ?? 0), r.photos) })),
    filtered: {
      ...filtered,
      rejected: moved(filtered.rejected, sign * rows.length, filtered.all),
      picks: moved(filtered.picks, -sign * rows.length, filtered.all)
    }
  };
}

export function formatBytes(bytes: number): string {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let v = bytes, i = 0;
  while (v >= 1000 && i < units.length - 1) (v /= 1000), (i += 1);
  return `${v < 10 && i ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

export const count = (n: number) => n.toLocaleString('en-US');

/** The camera's settings on one line; only what the file says. */
export function exposureLine(i: FileInfo): string {
  return [i.focal_mm && `${i.focal_mm} mm`, i.aperture && `f/${i.aperture}`, i.shutter, i.iso && `ISO ${i.iso}`].filter(Boolean).join(' · ');
}

export type Stray = PhotoKey & { name: string; width: number; height: number; rest: [number, number] };
/** Pictures with no camera data and not the size of the others: those a full pass leaves out, and
    those a project already held, which it is only told about. */
export type Strays = { left_out: Stray[]; suggested: Stray[] };

export function strayLine(kind: keyof Strays, list: Stray[]) {
  const n = list.length;
  const own = [...new Set(list.map((s) => `${s.width} × ${s.height}`))].join(', ');
  const why = `no camera data, ${own} against ${list[0].rest.join(' × ')} for the rest.`;
  const pictures = `${n} ${n === 1 ? 'picture' : 'pictures'}`;
  if (kind === 'left_out') return `${pictures} left out of full passes: ${why}`;
  return `${pictures} ${n === 1 ? 'looks' : 'look'} stray: ${why} They still go into a full pass: reject them in the library to leave them out.`;
}
