// What the catalog views compute (ADR-0004), as plain functions tested under node.
import type { CatalogParts, CatalogsView, Disk, StorageView } from './api.ts';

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

/** The stacked bar: each part's bytes and its share of the parts measured so far. */
export function partShares(parts: CatalogParts | null) {
  const total = PARTS.reduce((sum, p) => sum + (parts?.[p.id] ?? 0), 0);
  return PARTS.map((p) => {
    const bytes = parts?.[p.id] ?? null;
    return { ...p, bytes, share: total > 0 && bytes !== null ? bytes / total : 0 };
  });
}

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
  return { open: id, catalogs: view.catalogs.map((c) => ({ ...c, open: c.id === id })) };
}

/** A missing catalog's figures stay null for good, so they are not waited for. */
export function stillMeasuring(view: CatalogsView | null, storage: StorageView | null): boolean {
  const list = view?.catalogs.some((c) => c.exists && (c.bytes === null || c.projects === null)) ?? false;
  if (list || !storage) return list;
  const c = storage.catalog;
  return storage.home.bytes === null || c.bytes === null || !c.parts || PARTS.some((p) => c.parts![p.id] === null);
}

/** The Studio's reason without the HTTP status before it. */
export function reason(e: unknown): string {
  return (e as Error).message.replace(/^\d{3} /, '');
}
