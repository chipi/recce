// What a full pass says it left out: the datasheet's `registration`, in one line.

export interface Placed {
  photos?: number;
  registered?: number;
  share?: number;
}

/** A full pass's outcome, judged by the engine: the Studio has no threshold of its own. */
export interface Outcome {
  state: 'complete' | 'partial';
  poor: boolean;
  reasons: string[];
}

export interface OutcomeBadge {
  text: string;
  tone: 'warn' | 'err';
  title: string;
}

const toneOf = (outcome: Outcome | null | undefined) => (outcome?.poor ? 'err' : 'warn');

/** Null for a complete pass, and where there is no pass to speak of. */
export function outcomeBadge(outcome: Outcome | null | undefined): OutcomeBadge | null {
  if (outcome?.state !== 'partial') return null;
  return { text: outcome.poor ? 'Poor result' : 'Partial result', tone: toneOf(outcome), title: outcome.reasons.join('; ') };
}

/** The reasons that no warning beside them already says. */
export function unsaid(outcome: Outcome | null | undefined, said: (string | null | undefined)[]) {
  if (outcome?.state !== 'partial') return [];
  return outcome.reasons.filter((r) => !said.some((s) => s?.includes(r)));
}

export function placementLine(reg: Placed | undefined, outcome?: Outcome | null): { text: string; tone: 'warn' | 'err' } | null {
  const share = reg?.share;
  if (typeof share !== 'number' || share >= 1 || typeof reg?.photos !== 'number' || typeof reg.registered !== 'number') return null;
  const left = reg.photos - reg.registered;
  return { text: `${reg.registered} of ${reg.photos} photographs placed; ${left} ${left === 1 ? 'was' : 'were'} not`, tone: toneOf(outcome) };
}
