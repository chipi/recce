// The products a finished full pass does not have yet, offered beside those it has: each a job of
// its own that adds one (recon.service.products decides again, and refuses what cannot be made).
import type { RenderNode } from './api.ts';
import { offers } from './workflows.ts';

export type AdditionStep = 'dense' | 'splat';

export interface Addition {
  step: AdditionStep;
  label: string;
  /** Why it cannot be started, or null. */
  reason: string | null;
  /** What the person is asked to confirm. */
  confirm: string;
  /** What went wrong when the last pass tried to make it. */
  failed?: string;
}

export interface Failed {
  step: string;
  error: string;
}

const MADE: { step: AdditionStep; kind: string; label: string; stage: string; refused: string }[] = [
  { step: 'dense', kind: 'points', label: 'Points', stage: 'mesh/openmvs', refused: 'No render node here can build a point cloud' },
  { step: 'splat', kind: 'splat', label: 'Splat', stage: 'splat/brush', refused: 'No render node here can train a splat' }
];

/** `kinds`: the products the pass has. `nodes`: null while the server has not said.
    `named`: the nodes the workflow names for a step. `solved`: the pass solved cameras from the
    photographs, which a splat is trained from. `failed`: the extras the pass tried and lost. */
export function additions(
  kinds: string[],
  nodes: RenderNode[] | null,
  named: Partial<Record<AdditionStep, string[] | null>>,
  solved: boolean,
  failed: Failed[] = []
): Addition[] {
  return MADE.filter((m) => !kinds.includes(m.kind)).map(({ step, label, stage, refused }) => {
    const only = named[step];
    const able = (nodes ?? []).filter(
      (n) => offers(n, stage) && (n.state === 'idle' || n.state === 'busy') && (!only || only.includes(n.name))
    );
    const where = able.length ? ` · runs on ${able.map((n) => n.name).join(' or ')}` : '';
    const what =
      step === 'splat'
        ? solved
          ? "Train a splat from this pass's cameras"
          : 'Solve the cameras from the photographs, then train a splat'
        : 'Build the point cloud: the dense mesh step runs again from the photographs, and gives a dense mesh with it';
    const addition: Addition = { step, label, reason: nodes && !able.length ? refused : null, confirm: what + where };
    const lost = failed.find((f) => f.step === step);
    if (lost) {
      addition.label = `Try again: ${label.toLowerCase()}`;
      addition.failed = `${label} failed: ${lost.error}`;
    }
    return addition;
  });
}
