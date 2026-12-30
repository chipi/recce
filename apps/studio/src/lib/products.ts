// The full pass's products in the view: which one to load next, and how a long download says
// how far it is. The pressed product is always the one drawn.

export interface Product {
  kind: string;
  path: string;
  /** The kind whose file this one repeats: a pass without depth names its dense mesh twice. */
  same_as?: string;
  /** A mesh with a viewing copy: both files, and the size of the full one. */
  detail?: { light: string; full: string; bytes?: number };
  /** Its viewing copy is being made: the full file is loaded only when asked for. */
  making?: boolean;
  bytes?: number;
}

/** The file to load of a product: its viewing copy, or the full one for the kind asked in full.
    A cloud's copy has no full form in the view. */
export function toDraw(
  p: { kind: string; path: string; view_path?: string; view_making?: boolean; bytes?: number },
  fullKind: string | null
): Product {
  if (p.view_making && !p.view_path && fullKind !== p.kind) return { kind: p.kind, path: p.path, making: true, bytes: p.bytes };
  const light = p.view_path ?? p.path;
  if (!p.view_path || !(p.kind.startsWith('mesh') || p.kind === 'splat')) return { kind: p.kind, path: light };
  const detail = { light, full: p.path, bytes: p.bytes };
  return { kind: p.kind, path: fullKind === p.kind ? p.path : light, detail };
}

/** The products with a file of their own: one that repeats another's is not offered or loaded. */
export const distinct = <T extends { kind: string; same_as?: string }>(products: T[]) =>
  products.filter((p) => !p.same_as || !products.some((q) => q.kind === p.same_as));

/** `drawnPath` is the file on screen. A mesh of the pass goes in first: a splat is measured on it,
    and it is something to look at while a large splat downloads or its copy is made. */
export function productStep(products: Product[], chosen: string | null, drawnPath: string | null) {
  const of = (kind: string | null) => products.find((p) => p.kind === kind);
  const holds = (p: Product) => p.path === drawnPath || p.detail?.light === drawnPath || p.detail?.full === drawnPath;
  const drawn = products.find(holds) ?? null;
  const wanted = of(chosen) ?? products[0] ?? null;
  const first = [of('mesh_textured'), of('mesh'), of('mesh_dense')].find((p) => p && !p.making) ?? wanted;
  const load = !drawn ? first : wanted === drawn && drawn.path === drawnPath ? null : wanted;
  return { drawn: drawn?.kind ?? null, wanted, load: load?.making ? null : load };
}

interface Sheet {
  products?: { kind: string; path?: string; view_making?: boolean }[];
}

export const makingCopy = (sheet: Sheet | null) => !!sheet?.products?.some((p) => p.view_making);

/** What the datasheet asked again says while a copy is made: nothing yet, that this pass's is
    settled, or that the pass shown is another by now. */
export function copyStep(shown: Sheet, fresh: Sheet): 'wait' | 'take' | 'reload' {
  const files = (s: Sheet) => (s.products ?? []).map((p) => p.path).join('|');
  if (files(fresh) !== files(shown)) return 'reload';
  return makingCopy(fresh) ? 'wait' : 'take';
}

/** A full pass that placed cameras and holds no product's file. */
export function camerasOnly(sheet: { kind?: string; products?: { kind: string; path?: string }[] } | null, pass: { cameras: unknown[] } | null) {
  return sheet?.kind === 'full' && !!pass?.cameras.length && !sheet.products?.some((p) => p.path);
}

/** The line of such a pass. `addable` are the labels of what can be added now. */
export function camerasOnlyLine(cameras: number, points: number | null, addable: string[]) {
  const n = (count: number, what: string) => `${count.toLocaleString('en-US')} ${what}${count === 1 ? '' : 's'}`;
  const held = `This pass holds ${n(cameras, 'camera')}${points === null ? '' : ` and ${n(points, 'point')}`}.`;
  if (!addable.length) return held;
  const what = addable.map((label) => `a ${label.toLowerCase()}`).join(' or ');
  return `${held} ${what[0].toUpperCase()}${what.slice(1)} can be added above.`;
}

export function progressText(what: string, received: number, total: number | null) {
  const mb = (n: number) => Math.round(n / 1e6);
  if (total) return `Loading the ${what} · ${mb(received)} of ${mb(total)} MB`;
  return received ? `Loading the ${what} · ${mb(received)} MB` : `Loading the ${what}`;
}

export type Progress = (received: number, total: number | null) => void;

export async function readBytes(res: Response, progress: Progress): Promise<ArrayBuffer> {
  const total = Number(res.headers.get('content-length')) || null;
  if (!res.body) return res.arrayBuffer();
  // One buffer of the stated size: hundreds of megabytes are not held twice.
  let out = new Uint8Array(total ?? 1 << 20);
  let received = 0;
  const reader = res.body.getReader();
  progress(0, total);
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (received + value.length > out.length) {
      const larger = new Uint8Array(Math.max(out.length * 2, received + value.length));
      larger.set(out.subarray(0, received));
      out = larger;
    }
    out.set(value, received);
    received += value.length;
    progress(received, total);
  }
  return received === out.length ? out.buffer : out.buffer.slice(0, received);
}
