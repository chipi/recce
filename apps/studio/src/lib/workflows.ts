// What the Workflows page decides, apart from its markup.
import type { Catalogue, CatalogueStep, NodeState, RenderNode, StepState, UsedBy, WorkflowSteps, WorkflowSummary } from './api.ts';

export const stateWords: Record<NodeState, string> = { idle: 'Idle', busy: 'Working', paused: 'Paused', offline: 'Offline' };

export function defaultWorkflowId(list: WorkflowSummary[]): string {
  const system = list.filter((w) => w.system);
  return (system.find((w) => w.id === 'iphone') ?? system[0])?.id ?? '';
}

/** Every step of the catalogue with a state of its own, so a draft never shares objects with what was saved. */
export function draftOf(catalogue: Catalogue, steps: WorkflowSteps): WorkflowSteps {
  const out: WorkflowSteps = {};
  for (const step of catalogue.steps) {
    const s = steps[step.id];
    out[step.id] = {
      on: step.kind === 'always' || !!s?.on,
      settings: { ...Object.fromEntries(step.settings.map((f) => [f.key, f.default])), ...s?.settings },
      nodes: s?.nodes ? [...s.nodes] : null
    };
  }
  return out;
}

const canonical = (s: StepState) =>
  JSON.stringify([s.on, Object.keys(s.settings).sort().map((k) => [k, s.settings[k]]), s.nodes ? [...s.nodes].sort() : null]);

export function changed(catalogue: Catalogue, saved: WorkflowSteps, draft: WorkflowSteps): boolean {
  const a = draftOf(catalogue, saved);
  const b = draftOf(catalogue, draft);
  return catalogue.steps.some((s) => canonical(a[s.id]) !== canonical(b[s.id]));
}

export function stepsOn(catalogue: Catalogue, steps: WorkflowSteps): number {
  return catalogue.steps.filter((s) => s.kind === 'always' || steps[s.id]?.on).length;
}

export type Target = { name: string; state: NodeState | null; offers: boolean };

/** The nodes a step would go to: those it names, or every known one that offers its stage.
    `state` is null for a named node this Studio does not know. */
export function targetsOf(stage: string, named: string[] | null, nodes: RenderNode[]): Target[] {
  const of = (n: RenderNode): Target => ({ name: n.name, state: n.state, offers: n.stages.includes(stage) });
  if (!named) return nodes.filter((n) => n.stages.includes(stage)).map(of);
  return named.map((name) => {
    const n = nodes.find((x) => x.name === name);
    return n ? of(n) : { name, state: null, offers: false };
  });
}

/** Why a step would wait, or null. A busy node counts: it takes the task when it is free. */
export function waitReason(stage: string, named: string[] | null, nodes: RenderNode[]): string | null {
  if (!nodes.some((n) => n.stages.includes(stage))) return `No node this Studio knows offers ${stage}: this step would wait.`;
  const ready = targetsOf(stage, named, nodes).some((t) => t.offers && (t.state === 'idle' || t.state === 'busy'));
  if (ready) return null;
  return named
    ? 'None of the chosen nodes can take it now: this step would wait.'
    : `Every node that offers ${stage} is offline or paused: this step would wait.`;
}

/** Ticking a node narrows from "any"; unticking the last one goes back to it, never to nobody. */
export function toggleNode(named: string[] | null, name: string): string[] | null {
  const next = named?.includes(name) ? named.filter((n) => n !== name) : [...(named ?? []), name];
  return next.length ? next : null;
}

export const nodeStep = (s: CatalogueStep): s is CatalogueStep & { stage: string } => s.runs_on === 'node' && !!s.stage;

/** The versions behind the latest that projects still run. */
export function olderRuns(used: UsedBy, latest: number): { version: number; projects: { id: string; name: string }[] }[] {
  return Object.entries(used)
    .map(([v, projects]) => ({ version: Number(v), projects }))
    .filter((r) => r.version < latest && r.projects.length)
    .sort((a, b) => b.version - a.version);
}
