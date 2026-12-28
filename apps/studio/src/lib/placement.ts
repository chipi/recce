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

export type ProductStep = 'fused' | 'textured' | 'dense' | 'splat';

/** What became of one product of a full pass, as the Studio stored it. Beside the outcome, which
    is of the cameras alone. */
export interface ProductState {
  step: ProductStep;
  state: 'made' | 'failed' | 'carried' | 'skipped' | 'not asked';
  error?: string;
  /** The pass shown before has this product and this one does not. */
  previous?: string;
}

const PRODUCT: Record<ProductStep, string> = { fused: 'mesh', textured: 'textured mesh', dense: 'dense mesh', splat: 'splat' };
const READY: Record<ProductStep, string> = { ...PRODUCT, dense: 'dense mesh and point cloud' };

const lost = (states: ProductState[]) => states.filter((s) => s.state === 'failed' || (s.state === 'carried' && !!s.error));
const sentence = (text: string) => `${text[0].toUpperCase()}${text.slice(1).replace(/\.$/, '')}.`;

export const failedSteps = (states: ProductState[] | undefined) => lost(states ?? []).map((s) => s.step);

/** The mark beside the cameras' badge; null when no product failed. */
export function failedMark(states: ProductState[] | undefined) {
  const n = lost(states ?? []).length;
  return n ? `${n} ${n === 1 ? 'product' : 'products'} failed` : null;
}

/** What of the pass can be used, for a pass with a failed product. */
export function readyLine(states: ProductState[] | undefined) {
  if (!failedMark(states)) return null;
  const made = (states ?? []).filter((s) => s.state === 'made').map((s) => READY[s.step]);
  if (!made.length) return (states ?? []).some((s) => s.state === 'carried') ? null : 'No surface was made.';
  const last = made.pop()!;
  const one = !made.length && !last.includes(' and ');
  return sentence(`${made.length ? `${made.join(', ')} and ` : ''}${last} ${one ? 'is' : 'are'} ready`);
}

/** What an earlier pass has that this one did not make; `pass` names it where it can be opened. */
export function earlierNotes(states: ProductState[] | undefined): { text: string; pass: string | null }[] {
  return (states ?? []).flatMap((s): { text: string; pass: string | null }[] => {
    if (s.state === 'carried' && s.error) return [{ text: `The ${PRODUCT[s.step]} shown is an earlier pass's: this pass did not make it.`, pass: null }];
    return s.previous ? [{ text: `The previous pass has a ${PRODUCT[s.step]}.`, pass: s.previous }] : [];
  });
}

export const earlierLines = (states: ProductState[] | undefined) => earlierNotes(states).map((n) => n.text);

/** The pass in words: its cameras, what failed and why, and what is ready. */
export function productsLine(states: ProductState[] | undefined, reg?: Placed) {
  if (!failedMark(states)) return null;
  const said = [];
  if (typeof reg?.registered === 'number' && typeof reg.photos === 'number') said.push(`Cameras solved, ${reg.registered} of ${reg.photos}.`);
  said.push(...lost(states!).map((s) => sentence(`${PRODUCT[s.step]} failed: ${s.error ?? 'no reason given'}`)));
  const ready = readyLine(states);
  return [...said, ...(ready ? [ready] : [])].join(' ');
}
