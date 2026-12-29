// Comparing two passes in 3D (UXS-0001): which is A, which kinds are offered, what each side
// loads, and the sentences about the fit.
import type { Datasheet } from './api.ts';
import type { Difference } from './passes.ts';

export type Side = 'a' | 'b';
export type CompareKind = 'mesh_dense' | 'points';

export const KINDS: { id: CompareKind; label: string }[] = [
  { id: 'mesh_dense', label: 'Dense mesh' },
  { id: 'points', label: 'Points' }
];

/** `GET /projects/{id}/passes/alignment`: how B lies in A's frame. */
export interface Alignment {
  a: string;
  b: string;
  /** `a = scale * rotation * b + translation`; null when the two cannot be lined up. */
  fit: { scale: number; rotation: number[][]; translation: number[]; rms: number; matched: number } | null;
  why: 'no_cameras' | 'few_shared' | 'on_a_line' | 'disagree' | null;
  shared: number;
  placed: { a: number; b: number };
  error_share: number | null;
  error_limit: number;
  /** Both passes are at the phone's poses: nothing had to be fitted. */
  same_frame: boolean;
  /** Up in A's frame, where a pass determined it. */
  up: number[] | null;
}

/** The two ticked passes, the older first. `rows` are newest first. */
export const pairOf = <T extends { id: string }>(rows: T[], ticked: string[]) => rows.filter((r) => ticked.includes(r.id)).reverse();

export type SideProduct = { state: 'unknown' | 'none' | 'making' } | { state: 'ready'; path: string; copy: boolean };

export function productOf(sheet: Datasheet | null, kind: CompareKind): SideProduct {
  if (!sheet) return { state: 'unknown' };
  const found = sheet.products?.find((p) => p.kind === kind && p.path);
  if (!found) return { state: 'none' };
  if (found.view_making && !found.view_path) return { state: 'making' };
  return { state: 'ready', path: found.view_path ?? found.path!, copy: !!found.view_path };
}

export const offered = (sheets: (Datasheet | null)[], kind: CompareKind) => sheets.some((s) => productOf(s, kind).state !== 'none');

export const chosenKind = (asked: CompareKind | null, sheets: (Datasheet | null)[]): CompareKind | null =>
  asked && offered(sheets, asked) ? asked : (KINDS.find((k) => offered(sheets, k.id))?.id ?? null);

export const kindWords = (kind: CompareKind) => (kind === 'mesh_dense' ? 'dense mesh' : 'points');
export const missingWords = (kind: CompareKind) => `This pass has no ${kindWords(kind)}.`;

/** The Studio's limit for a viewing copy (recon.service.phone_copies.VIEW_BYTES). */
const VIEW_BYTES = 40_000_000;

/** A mesh without a viewing copy is either light already or one whose copy was not made. */
export const tooLarge = (kind: CompareKind, p: SideProduct, bytes: number) => kind === 'mesh_dense' && p.state === 'ready' && !p.copy && bytes > VIEW_BYTES;

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;
const listed = (words: string[]) => (words.length > 1 ? `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}` : words[0]);

function reason(al: Alignment) {
  if (al.why === 'few_shared') return `they share ${count(al.shared, 'placed photograph')} and three are needed`;
  if (al.why === 'on_a_line') return `their ${al.shared} shared camera positions lie on a line`;
  if (al.why === 'no_cameras') {
    const without = !al.placed.a && !al.placed.b ? 'neither' : al.placed.a ? 'B' : 'A';
    return `${without} kept ${without === 'neither' ? '' : 'no '}camera positions`;
  }
  // Rounded up: a share just over the limit must not read as the limit.
  const error = al.error_share === null ? '' : ` (error ${(Math.ceil(al.error_share * 100) / 100).toFixed(2)} of the camera spread, the limit is ${al.error_limit})`;
  return `their ${al.shared} shared camera positions do not agree${error}`;
}

export function fitWords(al: Alignment, differs: Difference[]): { text: string; warn: string | null } {
  if (!al.fit) {
    const which = differs.length ? `; they differ in ${listed(differs.map((d) => d.label.toLowerCase()))}` : '';
    return { text: `These two passes cannot be lined up: ${reason(al)}${which}.`, warn: null };
  }
  if (al.same_frame) return { text: "Both passes are in the phone's own frame.", warn: null };
  const left = al.shared - al.fit.matched;
  const most = Math.max(al.placed.a, al.placed.b);
  const warn = [
    left ? `${left} of the ${al.shared} shared photographs do not agree and are left out of the fit.` : '',
    al.shared < most / 2 ? `Few photographs are shared: ${al.shared}, of ${most} placed by one pass.` : ''
  ];
  return { text: `Lined up from the camera positions of ${count(al.fit.matched, 'shared photograph')}.`, warn: warn.filter(Boolean).join(' ') || null };
}

/** The fit as a 4x4 matrix, row by row. */
export function fitMatrix({ scale, rotation: r, translation: t }: NonNullable<Alignment['fit']>): number[] {
  const rows = r.flatMap((row, i) => [...row.map((v) => v * scale + 0), t[i]]);
  return [...rows, 0, 0, 0, 1];
}

export function keyAction(key: string, at: { typing: boolean; chord: boolean }): Side | 'fit' | null {
  if (at.typing || at.chord) return null;
  const k = key.toLowerCase();
  return k === 'a' || k === 'b' ? k : k === 'f' ? 'fit' : null;
}
