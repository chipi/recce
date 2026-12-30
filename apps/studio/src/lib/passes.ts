// A project's passes (GET /projects/{id}/passes). The project shows the newest; an earlier one is
// opened read-only by naming it in the page's address, `?pass=`. What two passes differ in is said
// from the list's own figures.
import type { Outcome, ProductState, ProductStep } from './placement.ts';
import { scaleShort } from './stats.ts';

export interface PassRow {
  id: string;
  made_at: string;
  /** The newest: what the project, the phone, shares and exports follow. */
  shown: boolean;
  workflow: { id: string; version: number; name: string | null } | null;
  /** Those that differ from the defaults; null for a pass that keeps none. */
  settings: Record<string, string | number> | null;
  outcome: Outcome | null;
  placed: number | null;
  total: number | null;
  /** For a pass from before the states were kept, only what was made. */
  products: ProductState[];
  bytes: number;
  scale: string | null;
  focal: string | null;
  points: number | null;
  /** When the view of its model was last captured; null: never. */
  picture: string | null;
  /** A product was added since. */
  picture_stale: boolean;
}

export const namedPass = (url: { searchParams: { get(name: string): string | null } }) => url.searchParams.get('pass') || null;

export const withPass = (href: string, pass: string | null) => (pass ? `${href}?pass=${encodeURIComponent(pass)}` : href);

export function passDate(iso: string) {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return 'an unknown date';
  const day = at.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  return `${day}, ${at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`;
}

/** The line over a page that shows the pass `named`. `rows` is null until the list is read. */
export function stripText(rows: PassRow[] | null, named: string) {
  if (!rows) return 'Showing an earlier pass.';
  const found = rows.find((r) => r.id === named);
  if (!found) return 'That pass is not among this project’s passes.';
  if (found.shown) return 'Showing the newest pass, read-only.';
  const newest = rows.find((r) => r.shown);
  return `Showing the pass of ${passDate(found.made_at)}.${newest ? ` The newest is ${passDate(newest.made_at)}.` : ''}`;
}

export const placedWords = (r: PassRow) => (r.placed === null || r.total === null ? '' : `${r.placed} of ${r.total} placed`);

const NAMES: Record<ProductStep, string> = { fused: 'Mesh', textured: 'Textured mesh', dense: 'Dense mesh', splat: 'Splat' };
const STATES: Record<ProductState['state'], string> = { made: 'made', failed: 'failed', carried: 'from an earlier pass', skipped: 'left out', 'not asked': 'not asked' };

export function productsWords(products: ProductState[]) {
  const said = products.filter((p) => p.state !== 'not asked').map((p) => `${NAMES[p.step]} ${STATES[p.state]}`);
  return said.length ? said.join(', ') : 'No product';
}

export interface ProductChip {
  step: ProductStep;
  label: string;
  /** How the chip is toned: made, failed, or neither (carried from an earlier pass, left out). */
  tone: 'ok' | 'err' | 'dim';
  title: string;
}

/** One chip a product the pass was asked for. */
export function productChips(products: ProductState[]): ProductChip[] {
  return products
    .filter((p) => p.state !== 'not asked')
    .map((p) => ({
      step: p.step,
      label: NAMES[p.step],
      tone: p.state === 'made' ? 'ok' : p.state === 'failed' ? 'err' : 'dim',
      title: `${NAMES[p.step]} ${STATES[p.state]}`
    }));
}

/** A pass's day and its time of day, apart: the list sets the time in the figures' type. */
export function passWhen(iso: string): { day: string; time: string } {
  const [day, time] = passDate(iso).split(', ');
  return { day, time: time ?? '' };
}

/** A pass's size in a few words. The list does not know whether positions came from a phone or
 * from GPS, so it says neither. */
export function sizeWords(scale: string | null) {
  if (!scale) return 'not stated';
  if (scale === 'metric-from-priors') return 'in metres, from positions';
  return scaleShort(scale).replace(/^Size /, '').replace(/^[A-Z]/, (c) => c.toLowerCase());
}

export const outcomeWords = (o: Outcome | null) => (!o ? 'not stated' : o.poor ? 'Poor result' : o.state === 'partial' ? 'Partial result' : 'Photographs placed');

export const workflowWords = (w: PassRow['workflow']) => (w ? `${w.name ?? w.id}, version ${w.version}` : 'not recorded');

const SETTINGS: Record<string, string> = {
  min_confidence: 'Lowest depth confidence',
  working_size: 'Working size',
  camera_model: 'Camera model',
  sift: 'Feature search',
  port: 'Housing port',
  lens: 'Lens',
  crop_to_subject: 'Crop to the subject'
};
export const settingName = (key: string) => SETTINGS[key] ?? key.replaceAll('_', ' ');

export interface Difference {
  label: string;
  a: string;
  b: string;
}

function settingRows(a: PassRow, b: PassRow): [string, string, string][] {
  const keys = [...new Set([...Object.keys(a.settings ?? {}), ...Object.keys(b.settings ?? {})])];
  if (!keys.length) {
    const said = (r: PassRow) => (r.settings ? 'defaults' : 'not kept');
    return [['Settings', said(a), said(b)]];
  }
  const said = (r: PassRow, key: string) => (r.settings ? String(r.settings[key] ?? 'default') : 'not kept');
  return keys.map((key) => [settingName(key), said(a, key), said(b, key)]);
}

function productRows(a: PassRow, b: PassRow): [string, string, string][] {
  const of = (r: PassRow, step: ProductStep) => r.products.find((p) => p.step === step);
  return (Object.keys(NAMES) as ProductStep[])
    .filter((step) => [of(a, step), of(b, step)].some((p) => p && p.state !== 'not asked'))
    .map((step) => {
      const said = (r: PassRow) => {
        const found = of(r, step);
        return found ? STATES[found.state] : 'not stated';
      };
      return [NAMES[step], said(a), said(b)];
    });
}

/** What differs between two passes; empty when the list's figures are the same. */
export function differences(a: PassRow, b: PassRow): Difference[] {
  const count = (n: number | null) => (n === null ? 'none' : n.toLocaleString('en-GB'));
  const rows: [string, string, string][] = [
    ['Workflow', workflowWords(a.workflow), workflowWords(b.workflow)],
    ...settingRows(a, b),
    ['Cameras', outcomeWords(a.outcome), outcomeWords(b.outcome)],
    ['Placed', placedWords(a).replace(' placed', '') || 'not stated', placedWords(b).replace(' placed', '') || 'not stated'],
    ...productRows(a, b),
    ['Size', sizeWords(a.scale), sizeWords(b.scale)],
    ['Focal length', a.focal ?? 'not stated', b.focal ?? 'not stated'],
    ['Dense points', count(a.points), count(b.points)]
  ];
  return rows.filter(([, x, y]) => x !== y).map(([label, x, y]) => ({ label, a: x, b: y }));
}

/** Two at most: a third takes the place of the one ticked first. */
export const tick = (ticked: string[], id: string) => (ticked.includes(id) ? ticked.filter((t) => t !== id) : [...ticked, id].slice(-2));

const PRODUCT_NAMES = new Set(Object.values(NAMES));

/** What a pass changed against the one before it: lines the list shows under the pass. Its
 * products are not among them (the chips show those), nor a change of dense points alone. */
export function changedSince(before: PassRow, r: PassRow, most = 3): Difference[] {
  return differences(before, r)
    .filter((d) => d.label !== 'Dense points' && !PRODUCT_NAMES.has(d.label))
    .slice(0, most);
}

/** The pass a product's file belongs to. */
export const passOfPath = (path: string) => /^recce\/reconstructions\/([^/]+)\//.exec(path)?.[1] ?? null;

/** A pass the list does not hold may want one: the service keeps a picture that is still good. */
export function wantsPicture(rows: PassRow[] | null, id: string) {
  const found = rows?.find((r) => r.id === id);
  return !found || found.picture === null || found.picture_stale;
}

export interface ViewState {
  rows: PassRow[] | null;
  /** The pass whose model is on screen. */
  pass: string | null;
  /** The page names an earlier pass. */
  named: boolean;
  /** A pointer is down on the view. */
  held: boolean;
  /** The window is not shown, so nothing has been drawn lately. */
  hidden: boolean;
  /** The person has moved the view since it was last framed. */
  moved: boolean;
}

/** What to do with the view once its model has had time to settle: try later, or capture it for
 * the project's card, for the pass, for both or for neither. */
export function viewPicture(v: ViewState): 'wait' | { card: boolean; pass: string | null } {
  if (v.held || v.hidden) return 'wait';
  return { card: !v.named, pass: v.pass && !v.moved && wantsPicture(v.rows, v.pass) ? v.pass : null };
}

/** The passes' pictures as object URLs, fetched once for each time one was taken. */
export function pictureCache(load: (id: string) => Promise<string | null>, free: (url: string) => void = (url) => URL.revokeObjectURL(url)) {
  const held = new Map<string, Promise<string | null>>();
  return {
    get(id: string, taken: string) {
      const key = `${id}@${taken}`;
      let found = held.get(key);
      if (!found) {
        found = load(id).catch(() => null);
        held.set(key, found);
        void found.then((url) => url ?? held.delete(key));
      }
      return found;
    },
    dispose() {
      for (const p of held.values()) void p.then((url) => url && free(url));
      held.clear();
    }
  };
}
