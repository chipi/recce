// One project's Library: the filter, the pages of photographs the grid has asked for, and the
// changes made to them. Kept while the Studio is open, so coming back finds the same place.
import { api, subscribe } from '../api.ts';
import {
  MAX_PAGE, NO_FILTER, NONE, PAGE, fromKey, keyOf, nextFilter, reflag, selectOf,
  type Counts, type Filter, type Filtered, type Flag, type LibraryRun, type PhotoKey, type PhotoList, type PhotoRow, type Selection
} from '../library.ts';
import { verifySummary, type InventoryCounts, type VerifyResult } from '../inventory.ts';
import { plain } from '../errors.ts';

export type Change = { flag: Flag; keys: PhotoKey[] };

export class Library {
  readonly id: string;
  filter = $state<Filter>({ ...NO_FILTER });
  selection = $state.raw<Selection>(NONE);
  /** The focus cell and where a shift range starts, as indexes of the filtered list. */
  focus = $state(0);
  anchor = 0;
  /** The first photograph in view, to come back to it. */
  first = 0;

  total = $state(0);
  counts = $state.raw<Counts>({ all: 0, rejected: 0, held: 0, damaged: 0 });
  runs = $state.raw<LibraryRun[]>([]);
  filtered = $state.raw<Filtered>({ all: 0, rejected: 0, picks: 0, attention: 0 });
  loaded = $state(false);
  /** How many the latest full pass did not place; null when nothing says. */
  unplaced = $state<number | null>(null);
  error = $state('');
  private pages = $state.raw(new Map<number, PhotoRow[]>());
  private asked = new Set<number>();
  private wanted: number[] = [0];
  private gen = 0;
  private queue: Promise<unknown> = Promise.resolve();
  inventories = $state.raw(new Map<string, InventoryCounts>());

  constructor(id: string) {
    this.id = id;
  }

  row(i: number): PhotoRow | undefined {
    return this.pages.get(Math.floor(i / PAGE))?.[i % PAGE];
  }

  private take(list: PhotoList) {
    this.counts = list.counts;
    this.runs = list.runs;
    this.filtered = list.filtered;
    this.unplaced = list.unplaced ?? null;
  }

  /** Every row a filter matches, in pages as large as the Studio gives. */
  private async every(filter: Filter, offsetFrom = 0, end = Infinity): Promise<{ rows: PhotoRow[]; list: PhotoList }> {
    const rows: PhotoRow[] = [];
    let list: PhotoList;
    let offset = offsetFrom;
    do {
      list = await api.photos(this.id, filter, offset, Math.min(MAX_PAGE, end - offset));
      rows.push(...list.photos);
      offset += list.photos.length;
    } while (list.photos.length && offset < Math.min(list.total, end));
    return { rows, list };
  }

  /** The filter or the photographs changed. `keep` shows the old rows until the new ones are here. */
  async reload(keep = false) {
    const gen = ++this.gen;
    this.asked.clear();
    if (!keep) {
      this.pages = new Map();
      this.loaded = false;
    }
    const filter = $state.snapshot(this.filter);
    try {
      const wanted = this.wanted.length ? this.wanted : [0];
      const got = await Promise.all(wanted.map((p) => api.photos(this.id, filter, p * PAGE, PAGE)));
      if (gen !== this.gen) return;
      this.take(got[0]);
      this.total = got[0].total;
      this.pages = new Map(wanted.map((p, i) => [p, got[i].photos]));
      for (const p of wanted) this.asked.add(p);
      if (this.focus >= this.total) this.focus = Math.max(0, this.total - 1);
      this.error = '';
      this.loaded = true;
    } catch (e) {
      if (gen !== this.gen) return;
      this.error = plain(e);
      this.loaded = true;
    }
  }

  /** Fetches the pages the viewport is near. */
  need(pages: number[]) {
    this.wanted = pages;
    if (!this.loaded) return;
    for (const p of pages) void this.page(p);
  }

  private async page(p: number) {
    if (this.pages.has(p) || this.asked.has(p)) return;
    this.asked.add(p);
    const gen = this.gen;
    try {
      const list = await api.photos(this.id, $state.snapshot(this.filter), p * PAGE, PAGE);
      if (gen !== this.gen) return;
      this.take(list);
      this.total = list.total;
      this.pages = new Map(this.pages).set(p, list.photos);
    } catch (e) {
      if (gen !== this.gen) return;
      this.asked.delete(p);
      this.error = plain(e);
    }
  }

  setFilter(next: Partial<Filter>) {
    this.filter = nextFilter(this.filter, next);
    this.selection = NONE;
    this.focus = this.anchor = this.first = 0;
    this.wanted = [0];
    void this.reload();
  }

  /** The keys of the indexes [a, b], loading what the grid has not. */
  async keysBetween(a: number, b: number): Promise<string[]> {
    const have: string[] = [];
    for (let i = a; i <= b; i += 1) {
      const row = this.row(i);
      if (!row) return (await this.every($state.snapshot(this.filter), a, b + 1)).rows.map(keyOf);
      have.push(keyOf(row));
    }
    return have;
  }

  private rowsWith(keys: ReadonlySet<string>): PhotoRow[] {
    return [...this.pages.values()].flat().filter((r) => keys.has(keyOf(r)));
  }

  private paint(keys: ReadonlySet<string> | null, flag: Flag) {
    const set = (r: PhotoRow) => (!keys || keys.has(keyOf(r)) ? { ...r, flag } : r);
    this.pages = new Map([...this.pages].map(([p, rows]) => [p, rows.map(set)]));
  }

  /**
   * Rejects or restores the selection, or `only`. The cells change at once; the answer is what
   * actually changed, for Undo.
   */
  flag(flag: Flag, only?: PhotoKey[]): Promise<Change | null> {
    const selection = this.selection;
    const bySelect = !only && selection.all;
    const keys = only ? new Set(only.map(keyOf)) : selection.all ? null : selection.keys;
    const filter = $state.snapshot(this.filter);
    const known = keys ? this.rowsWith(keys).filter((r) => r.flag !== flag) : [];
    const before = { counts: this.counts, runs: this.runs, filtered: this.filtered };
    if (known.length) ({ counts: this.counts, runs: this.runs, filtered: this.filtered } = reflag(before, known, flag));
    this.paint(keys, flag);
    const work = this.queue.then(async (): Promise<Change | null> => {
      try {
        let changed: PhotoKey[];
        const other = flag === 'rejected' ? 'none' : 'rejected';
        if (bySelect) {
          const select = selectOf(filter);
          // Asked before the change: afterwards nothing says which ones it was.
          const already = select.flag && select.flag !== other;
          changed = already ? [] : (await this.every({ ...filter, flag: other === 'none' ? 'picks' : 'rejected' })).rows.map(pick);
          await api.flagPhotos(this.id, { select, flag });
        } else {
          changed = [...(keys as ReadonlySet<string>)].map(fromKey);
          const loaded = new Map(known.map((r) => [keyOf(r), true]));
          const res = await api.flagPhotos(this.id, { photos: changed, flag });
          // Some may have been as asked already: those are not undone.
          if (res.changed < changed.length) changed = changed.filter((k) => loaded.has(keyOf(k)));
        }
        this.error = '';
        await this.reload(true);
        return { flag, keys: changed };
      } catch (e) {
        this.counts = before.counts;
        this.runs = before.runs;
        this.filtered = before.filtered;
        await this.reload(true);
        this.error = plain(e);
        return null;
      }
    });
    this.queue = work;
    return work;
  }

  async loadInventories() {
    const todo = this.runs.map((r) => r.run_id);
    const out = new Map(this.inventories);
    for (let i = 0; i < todo.length; i += 4) {
      await Promise.all(
        todo.slice(i, i + 4).map((run) =>
          api.runInventory(this.id, run).then(
            (inv) => void out.set(run, inv),
            () => undefined
          )
        )
      );
      this.inventories = new Map(out);
    }
  }
}

const pick = (r: PhotoRow): PhotoKey => ({ run_id: r.run_id, photo_id: r.photo_id });

const libraries = new Map<string, Library>();
export function libraryOf(id: string): Library {
  let l = libraries.get(id);
  if (!l) libraries.set(id, (l = new Library(id)));
  return l;
}

/** A check of the originals outlives the page that started it. */
export type Verify = { running: boolean; checked: number; total: number; result: VerifyResult | null; error: string };
export const verifies = $state<Record<string, Verify>>({});

export async function verifyOriginals(id: string) {
  if (verifies[id]?.running) return;
  verifies[id] = { running: true, checked: 0, total: 0, result: null, error: '' };
  const v = verifies[id];
  const stop = subscribe(id, {
    state: () => {},
    event: (e) => {
      const ev = e as { type: string; data: { checked?: number; total?: number } };
      if (ev.type !== 'verify_progress') return;
      v.checked = ev.data.checked ?? 0;
      v.total = ev.data.total ?? 0;
    }
  });
  try {
    v.result = await api.verify(id);
    // Statuses may have changed.
    if (verifySummary(v.result) === null || libraryOf(id).counts.damaged) void libraryOf(id).reload(true);
  } catch (e) {
    v.error = plain(e);
  } finally {
    v.running = false;
    stop();
  }
}
