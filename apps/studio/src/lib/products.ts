// The full pass's products in the view: which one to load next, and how a long download says
// how far it is. The pressed product is always the one drawn.

export interface Product {
  kind: string;
  path: string;
  /** The kind whose file this one repeats: a pass without depth names its dense mesh twice. */
  same_as?: string;
  /** A mesh with a viewing copy: both files, and the size of the full one. */
  detail?: { light: string; full: string; bytes?: number };
}

/** The file to load of a product: its viewing copy, or the full one for the kind asked in full.
    A cloud's copy has no full form in the view. */
export function toDraw(
  p: { kind: string; path: string; view_path?: string; bytes?: number },
  fullKind: string | null
): Product {
  const light = p.view_path ?? p.path;
  if (!p.view_path || !p.kind.startsWith('mesh')) return { kind: p.kind, path: light };
  const detail = { light, full: p.path, bytes: p.bytes };
  return { kind: p.kind, path: fullKind === p.kind ? p.path : light, detail };
}

/** The products with a file of their own: one that repeats another's is not offered or loaded. */
export const distinct = <T extends { kind: string; same_as?: string }>(products: T[]) =>
  products.filter((p) => !p.same_as || !products.some((q) => q.kind === p.same_as));

/** `drawnPath` is the file on screen. The textured or plain mesh goes in first: a splat is
    measured on it, and it is something to look at while a large splat downloads. */
export function productStep(products: Product[], chosen: string | null, drawnPath: string | null) {
  const of = (kind: string | null) => products.find((p) => p.kind === kind);
  const holds = (p: Product) => p.path === drawnPath || p.detail?.light === drawnPath || p.detail?.full === drawnPath;
  const drawn = products.find(holds) ?? null;
  const wanted = of(chosen) ?? products[0] ?? null;
  const first = of('mesh_textured') ?? of('mesh') ?? wanted;
  const load = !drawn ? first : wanted === drawn && drawn.path === drawnPath ? null : wanted;
  return { drawn: drawn?.kind ?? null, wanted, load };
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
