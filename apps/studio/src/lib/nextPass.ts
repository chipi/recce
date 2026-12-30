// "Before the next pass" (GET /projects/{id}/next-pass). The service chooses, ranks and words it,
// for the Studio and the phone alike; this only draws it.

export interface NextThing {
  id: string;
  number: number;
  state: 'new' | 'open' | 'fixed';
  do: string;
  why: string;
  where: string;
}

export interface NextPass {
  state: 'ready';
  title: string;
  change: string | null;
  added: string | null;
  headline: string | null;
  things: NextThing[];
  top: number;
  note: string | null;
  cannot_tell: string[];
  /** The block stands, and the Studio is still reading the pass: a later answer may hold more. */
  more?: { state: 'computing'; retry_after_s: number };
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
