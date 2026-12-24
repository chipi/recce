// What arrived whole and what did not (RFC-0022), as the Studio's pages say it.

export type InventoryCounts = {
  declared: number;
  received: number;
  verified: number;
  rejected: number;
  omitted: number;
  missing: number;
  mismatch: number;
  dropped: number;
  unverified: number;
};
export type InventoryItem = { id: string; role: string; status: string; reason?: string };
export type Inventory = InventoryCounts & { items?: InventoryItem[] };

export type Where = { run: string; id: string; role: string };
export type VerifyResult = { checked: number; ok: number; mismatch: (Where & { expected: string; got: string })[]; missing: Where[]; unhashed: number };

export type Tone = 'ok' | 'dim' | 'warn' | 'err';
export type InventoryPart = { id: keyof InventoryCounts; label: string; n: number; tone: Tone };

const PARTS: [keyof InventoryCounts, string, Tone][] = [
  ['verified', 'verified', 'ok'],
  ['unverified', 'unverified', 'dim'],
  ['omitted', 'left out', 'warn'],
  ['rejected', 'refused', 'err'],
  ['missing', 'missing', 'err'],
  ['mismatch', 'mismatched', 'err'],
  ['dropped', 'dropped', 'warn']
];

/** The line's parts: zeros left out, except verified. Nothing for a run with no inventory. */
export function inventoryParts(c: InventoryCounts): InventoryPart[] {
  if (!c.declared) return [];
  return PARTS.map(([id, label, tone]) => ({ id, label, n: c[id] ?? 0, tone: c[id] ? tone : ('dim' as Tone) })).filter(
    (p) => p.n > 0 || p.id === 'verified'
  );
}

/** A finished check in one line, or null when some files are wrong. */
export function verifySummary(r: VerifyResult): string | null {
  if (r.mismatch.length || r.missing.length) return null;
  const extra = r.unhashed ? `; ${r.unhashed.toLocaleString('en-US')} have no hash on record` : '';
  return `All ${r.ok.toLocaleString('en-US')} files match${extra}.`;
}
