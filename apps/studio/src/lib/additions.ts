// The products a finished full pass does not have yet, offered beside those it has: each a job of
// its own that adds one (recon.service.products decides again, and refuses what cannot be made).
import type { RenderNode, StageProgram } from './api.ts';
import { offers } from './workflows.ts';

export type AdditionStep = 'fused' | 'dense' | 'splat';

export interface Addition {
  step: AdditionStep;
  label: string;
  /** The product the label names, for its picture. */
  product: string;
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

// The mesh fused from depth is no addition: it is offered only after it failed.
const MADE: { step: AdditionStep; kind: string | null; label: string; stage: string; refused: string }[] = [
  { step: 'fused', kind: null, label: 'Mesh', stage: 'mesh/tsdf', refused: 'No render node here can fuse a mesh from depth' },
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
  failed: Failed[] = [],
  here: Record<string, StageProgram> = {}
): Addition[] {
  const bare = !kinds.length;
  return MADE.flatMap(({ step, kind, label, stage, refused }) => {
    // A texture is made by the same addition as the mesh it is laid on.
    const lost = failed.find((f) => f.step === step) ?? (step === 'fused' ? failed.find((f) => f.step === 'textured') : undefined);
    // A product that is shown and failed all the same is an earlier pass's.
    if (!lost && (kind === null || kinds.includes(kind))) return [];
    const only = named[step];
    const able = (nodes ?? []).filter(
      (n) => offers(n, stage) && (n.state === 'idle' || n.state === 'busy') && (!only || only.includes(n.name))
    );
    // What a download gives this computer can be asked for: the person is asked when it starts.
    const own = here[stage];
    const gets = own?.state === 'download' || own?.state === 'installed';
    const where = able.length ? ` · runs on ${able.map((n) => n.name).join(' or ')}` : gets ? ' · on this computer, after a download you are asked about' : '';
    const what =
      step === 'splat'
        ? solved
          ? "Train a splat from this pass's cameras"
          : 'Solve the cameras from the photographs, then train a splat'
        : step === 'fused'
          ? "Fuse the mesh from the phone's depth and texture it"
          : bare
            ? 'Build the dense mesh and point cloud from the photographs'
            : 'Build the point cloud: the dense mesh step runs again from the photographs, and gives a dense mesh with it';
    const product = lost?.step ?? (step === 'dense' ? 'points' : step);
    const addition: Addition = { step, label, product, reason: nodes && !able.length && !gets ? own?.why || refused : null, confirm: what + where };
    // With no product yet, the step is named for the mesh a person is after.
    if (!lost && step === 'dense' && bare) Object.assign(addition, { label: 'Dense mesh', product: 'mesh_dense' });
    if (lost) {
      const name = lost.step === 'textured' ? 'textured mesh' : step === 'dense' ? 'dense mesh' : label.toLowerCase();
      addition.label = `Make the ${name} again`;
      addition.failed = `${name[0].toUpperCase()}${name.slice(1)} failed: ${lost.error}`;
    }
    return [addition];
  });
}
