// What the catalog views compute (ADR-0004), as plain functions tested under node.
import type { CatalogParts, CatalogsView, Disk, StorageView } from './api.ts';
import type { OldCopiesView } from './storage.ts';

const UNITS = ['B', 'kB', 'MB', 'GB', 'TB', 'PB'];

/** Decimal units, as disks are sold: "412 GB", "1.9 TB". */
export function formatBytes(n: number): string {
  let v = Math.max(0, n);
  let u = 0;
  while (v >= 999.5 && u < UNITS.length - 1) {
    v /= 1000;
    u += 1;
  }
  return `${u === 0 || v >= 100 ? Math.round(v) : Number(v.toFixed(1))} ${UNITS[u]}`;
}

export function diskText(d: Disk): string {
  return `${formatBytes(d.free_bytes)} free of ${formatBytes(d.total_bytes)}`;
}

export function usedShare(d: Disk): number {
  return d.total_bytes > 0 ? Math.min(1, Math.max(0, 1 - d.free_bytes / d.total_bytes)) : 0;
}

export const PARTS = [
  { id: 'originals', label: 'Originals' },
  { id: 'results', label: 'Results' },
  { id: 'caches', label: 'Caches' },
  { id: 'catalog', label: 'Catalog data' }
] as const;

/** Where a new catalog goes when no folder is given: beside the first, the default one. */
export function defaultPath(view: CatalogsView | null, name: string): string {
  const first = view?.catalogs[0]?.path.replace(/[/\\]+$/, '');
  if (!first) return '';
  const cut = Math.max(first.lastIndexOf('/'), first.lastIndexOf('\\'));
  const folder = name.trim().toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-+|-+$/g, '');
  return first.slice(0, cut + 1) + (folder || '<name>');
}

/** The view with another catalog open, ahead of the Studio's own answer. */
export function markOpen(view: CatalogsView, id: string): CatalogsView {
  return { ...view, open: id, catalogs: view.catalogs.map((c) => ({ ...c, open: c.id === id })) };
}

/** The service's message names the paths too; they are shown on their own, so once is enough. */
export function damagedNotice(view: CatalogsView | null): { text: string; kept: string; found: string[] } | null {
  if (!view?.damaged) return null;
  const { message, kept, found } = view.damaged;
  const text = message.replace(` The damaged file is kept at ${kept}.`, '').replace(` Found beside it and not added: ${found.join(', ')}.`, '');
  return { text, kept, found };
}

/** Said with the folders found beside a damaged list: a folder records no catalog name. */
export const FOUND_NAME_NOTE = 'Add takes the folder’s name, which may differ from what the catalog was called before.';

/** The name a found folder is added under: its own, at the length a catalog's name may have. */
export function folderName(path: string): string {
  const own = path.replace(/[/\\]+$/, '').split(/[/\\]/).pop() ?? '';
  return own.slice(0, 200).trim() || 'Catalog';
}

/**
 * Whether to ask again: `rows` is each catalog's storage, `places` each catalog's old copies.
 * A missing catalog's or folder's figures stay null for good, and what is unreachable waits for
 * a person, so none of those are waited for.
 */
export function stillMeasuring(view: CatalogsView | null, storage: StorageView | null, rows: StorageView[] = [], places: OldCopiesView[] = []): boolean {
  if (places.some((p) => p.measuring?.length)) return true;
  const inRows = rows.some(
    (s) => s.catalog.forgotten_state === 'measuring' || Object.values(s.catalog.locations ?? {}).some((r) => r.bytes === null && r.state !== 'missing')
  );
  const list = view?.catalogs.some((c) => c.exists && (c.bytes === null || c.projects === null)) ?? false;
  if (inRows || list || !storage) return inRows || list;
  const c = storage.catalog;
  return storage.home.bytes === null || c.bytes === null || !c.parts || PARTS.some((p) => c.parts![p.id] === null);
}

/** The Studio's reason without the HTTP status before it. */
export function reason(e: unknown): string {
  return (e as Error).message.replace(/^\d{3} /, '');
}
