// Names and keys shared by the store, the scene and the panels. Colours are tokens in app.css
// (--run-N, --gap-<kind>); markup uses them with var(), the scene reads them per theme.
import type { Camera } from './api.ts';

/** A photo id repeats in every run (000001.png), so a camera is keyed by run and photo. */
export function camKey(cam: { run_id: string; photo_id: string }) {
  return `${cam.run_id}/${cam.photo_id}`;
}

export function heldKey(h: { photo_id: string; run_id?: string }) {
  return `${h.run_id ?? ''}/${h.photo_id}`;
}

export const isConfirmed = (c: Camera) => c.confirmed ?? c.registered;

/** Each kind asks for a different thing on site, so pins and cards are coloured by kind. */
export const GAP_KINDS: Record<string, string> = {
  not_seen: 'Not seen yet: go there',
  no_depth: 'No depth back: glass, dark or glossy',
  few_photos: 'Seen by one photo only',
  grazing: 'Seen only at a steep angle',
  far: 'Seen only from far away',
  pose_disagreement: 'Photos and tracking disagree',
  photo_not_joined: 'Photo did not join',
  thin_angle: 'Seen from too narrow an angle'
};

export const gapLabel = (kind: string) => GAP_KINDS[kind] ?? kind.replaceAll('_', ' ');
export const gapToken = (kind: string) => (kind in GAP_KINDS ? `--gap-${kind.replaceAll('_', '-')}` : '--gap-other');
export const gapVar = (kind: string) => `var(${gapToken(kind)})`;

export const RUN_TOKENS = ['--run-1', '--run-2', '--run-3', '--run-4'];
export const runToken = (i: number) => RUN_TOKENS[i % RUN_TOKENS.length];
export const runVar = (i: number) => `var(${runToken(i)})`;

type Product = { kind: string; file?: string; path?: string };

/** The full pass's mesh to show: the one painted with the photographs when the Studio holds it. */
export function fullMeshProduct(products: Product[] | undefined): Product | null {
  const held = (kind: string) => products?.find((p) => p.kind === kind && p.path) ?? null;
  return held('mesh_textured') ?? held('mesh');
}
