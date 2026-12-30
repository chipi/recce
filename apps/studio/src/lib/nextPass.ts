// "Before the next pass" (GET /projects/{id}/next-pass). The service chooses, ranks and words it,
// for the Studio and the phone alike; this only draws it.

export type V3 = [number, number, number];

export interface Ref {
  run_id: string;
  photo_id: string;
}

export interface Picture extends Ref {
  /** Degrees clockwise that stand the picture upright; the mark is on the upright picture. */
  turn?: number;
  mark?: { x: number; y: number } | null;
  /** A side's photographs: the place among the pass's, from 1. */
  number?: number;
}

export interface Region {
  centre: V3;
  radius: number;
}

export interface Stand {
  position: V3;
  toward: V3;
  suggested?: boolean;
}

export interface PlacedOf {
  place?: Region | null;
}

/** The side that was never photographed: degrees counter-clockwise from the frame's x axis, seen
    from above, around `centre`; the gap runs from `from_deg` to `to_deg`. */
export interface Arc {
  centre: V3;
  radius: number;
  from_deg: number;
  to_deg: number;
  mid: number;
}

export interface NextThing {
  id: string;
  number: number;
  state: 'new' | 'open' | 'fixed';
  do: string;
  why: string;
  where: string;
  kind?: string;
  picture?: Picture | null;
  seen_by?: Ref[];
  stand?: Stand[];
  places?: (PlacedOf & { stand?: Stand[] })[];
  arc?: Arc;
  between?: Picture[];
}

export interface NextFixed {
  id: string;
  number: number;
  do: string;
  places?: PlacedOf[];
}

export interface NextPass {
  state: 'ready';
  title: string;
  change: string | null;
  added: string | null;
  headline: string | null;
  things: NextThing[];
  fixed?: NextFixed[];
  top: number;
  note: string | null;
  cannot_tell: string[];
  /** The block stands, and the Studio is still reading the pass: a later answer may hold more. */
  more?: { state: 'computing'; retry_after_s: number };
  /** The pass's rough surface and what counts as weak on it (ADR-0037). */
  rough?: { url: string; few_views: number; narrow_deg: number } | null;
  /** Only with `?map=true`. */
  frame?: { name: string; up: string | null };
  cameras?: (Ref & { position: V3 })[];
}

export type NextPassAnswer = NextPass | { state: 'none' } | { state: 'computing'; retry_after_s: number };

export const shownThings = (block: NextPass, all: boolean) => (all ? block.things : block.things.slice(0, block.top));

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', () => (clearTimeout(timer), done()), { once: true });
  });

/** Asks until the Studio has read the whole pass, telling each answer; nothing after `signal` aborts. A
    failure is thrown. */
export async function watchNextPass(ask: () => Promise<NextPassAnswer>, tell: (a: NextPassAnswer) => void, signal: AbortSignal, wait = sleep) {
  while (!signal.aborted) {
    const got = await ask();
    if (signal.aborted) return;
    tell(got);
    const later = got.state === 'computing' ? got : got.state === 'ready' ? got.more : undefined;
    if (!later) return;
    await wait(later.retry_after_s * 1000, signal);
  }
}
