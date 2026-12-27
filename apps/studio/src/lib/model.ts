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
  not_seen: 'Hidden side',
  no_depth: 'Shiny spot',
  few_photos: 'Few photos',
  grazing: 'Slanted view',
  far: 'Too far',
  pose_disagreement: 'Misplaced',
  photo_not_joined: 'Not used',
  thin_angle: 'One side'
};

export const gapLabel = (kind: string) => GAP_KINDS[kind] ?? kind.replaceAll('_', ' ');
export const gapToken = (kind: string) => (kind in GAP_KINDS ? `--gap-${kind.replaceAll('_', '-')}` : '--gap-other');
export const gapVar = (kind: string) => `var(${gapToken(kind)})`;

export const RUN_TOKENS = ['--run-1', '--run-2', '--run-3', '--run-4'];
export const runToken = (i: number) => RUN_TOKENS[i % RUN_TOKENS.length];
export const runVar = (i: number) => `var(${runToken(i)})`;

type Product = { kind: string; file?: string; path?: string };

/** Whether the floor grid is drawn: as the person chose, and unasked only where a floor was set
    (nothing else says where it is, and it would cross the model) and no splat or cloud is shown. */
export const gridShown = (chosen: boolean | undefined, floorKnown: boolean, overSplat: boolean) => chosen ?? (floorKnown && !overSplat);

/** The full pass's mesh to show: the one painted with the photographs when the Studio holds it. */
export function fullMeshProduct(products: Product[] | undefined): Product | null {
  const held = (kind: string) => products?.find((p) => p.kind === kind && p.path) ?? null;
  return held('mesh_textured') ?? held('mesh');
}

/**
 * How far to turn a photograph, clockwise in degrees, so it shows the way the phone was held.
 * ARKit's frames are always in the sensor's landscape orientation; the pose says where the world's
 * up (+z) falls in the image: towards its top (0), its right (turn 270), its bottom (180) or its
 * left (90). Geometry keeps the frame as it is; only what a person looks at is turned.
 */
export function uprightTurn(cam: {
  orientation?: { x: number; y: number; z: number; w: number } | null;
  upright?: boolean;
}): 0 | 90 | 180 | 270 {
  const q = cam.orientation;
  // A photograph that is not the phone's has upright pixels already.
  if (!q || cam.upright) return 0;
  const { x, y, z, w } = q;
  // The camera's x (image right) and y (image down) axes in the world: rows of R^T, i.e. R's columns.
  const xUp = 2 * (x * z - w * y); // world z of the camera's x axis
  const yUp = 2 * (y * z + w * x); // world z of the camera's y axis
  if (Math.abs(yUp) >= Math.abs(xUp)) return yUp < 0 ? 0 : 180;
  return xUp > 0 ? 270 : 90;
}
