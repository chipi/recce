// The latest full pass's findings (GET /projects/{id}/findings): what the pass's own figures show,
// with no model. `possible` is what was not measured and is never shown as fact.

export interface FindingEvidence {
  what: string;
  value: unknown;
  unit: string;
  estimate?: boolean;
}

export interface Finding {
  id: string;
  severity: 'blocks' | 'weakens' | 'limit' | 'note';
  title: string;
  because: string;
  instruction: string | null;
  evidence: FindingEvidence[];
  photographs: { run_id: string; photo_id: string }[];
  /** Photographs beyond those listed. */
  more: number;
  /** What the finding says of one photograph it names; null where it concerns the set. */
  weak: string | null;
}

export type Findings =
  | { reconstruction: string; state: 'computing'; retry_after_s: number }
  | { reconstruction: string; state: 'ready'; measured: Finding[]; possible: Finding[]; not_computed: { what: string; why: string }[] };

export type ReadyFindings = Extract<Findings, { state: 'ready' }>;

export const POSSIBLE_TITLE = 'Possible causes (not measured)';

export function evidenceLine(e: FindingEvidence) {
  const value = e.value === null || e.value === undefined ? 'not stated' : typeof e.value === 'object' ? JSON.stringify(e.value) : String(e.value);
  const said = `${e.what}: ${value}${e.unit ? ` ${e.unit}` : ''}`;
  return e.estimate ? `Estimate, ${said}` : said;
}

/** For a short list: measured ones only, in the coach's order. */
export const topFindings = (found: ReadyFindings, most = 3) => found.measured.slice(0, most);

export interface Weakness {
  id: string;
  text: string;
  measured: boolean;
}

/** Why one photograph is weak, by the findings that name it. `notPlacedSaid`: the pane already
    says that the pass did not place it. */
export function weaknesses(found: ReadyFindings, run: string, photo: string, notPlacedSaid = false): Weakness[] {
  const of = (list: Finding[], measured: boolean) =>
    list
      .filter((f) => f.weak && !(notPlacedSaid && f.id === 'photographs-not-placed'))
      .filter((f) => f.photographs.some((p) => p.run_id === run && p.photo_id === photo))
      .map((f) => ({ id: f.id, text: f.weak!, measured }));
  return [...of(found.measured, true), ...of(found.possible, false)];
}

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', () => (clearTimeout(timer), done()), { once: true });
  });

/** Asks until the analysis is ready, telling each answer; nothing after `signal` aborts. A
    failure is thrown. */
export async function watchFindings(ask: () => Promise<Findings>, tell: (f: Findings) => void, signal: AbortSignal, wait = sleep) {
  while (!signal.aborted) {
    const found = await ask();
    if (signal.aborted) return;
    tell(found);
    if (found.state === 'ready') return;
    await wait(found.retry_after_s * 1000, signal);
  }
}
