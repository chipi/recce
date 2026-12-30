// What the Workflows page decides, apart from its markup.
import type { Catalogue, CatalogueStep, NodeState, RenderNode, SettingSpec, StepState, UsedBy, WorkflowChosen, WorkflowSteps, WorkflowSummary } from './api.ts';

export const stateWords: Record<NodeState, string> = { idle: 'Idle', busy: 'Working', paused: 'Paused', offline: 'Offline' };

/** A node's state, or why it rests: it is reachable and takes no new work just now. */
export const nodeWords = (n: { state: NodeState; resting?: string }) => (n.resting ? `Resting: ${n.resting}` : stateWords[n.state]);
/** The state's dot; a resting node has the paused one's. */
export const nodeDot = (n: { state: NodeState | null; resting?: string }) => (n.resting ? 'paused' : n.state);

/** What a project says until its first photographs choose its workflow. */
export const FROM_PHOTOGRAPHS = 'Chosen from your photographs';

export function chosenLine(chosen: WorkflowChosen): string {
  return `Workflow: ${chosen.name}, chosen because ${chosen.why}.`;
}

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

/** Whether a pass of this workflow makes the cameras alone: photographs, and no product on. */
export function camerasOnly(steps: WorkflowSteps): boolean {
  return !!steps.sfm?.on && !['phone', 'fused', 'dense', 'splat'].some((id) => steps[id]?.on);
}

export const CAMERAS_ONLY = 'Makes the cameras and their points; add products from the pass.';

export function stepsOn(catalogue: Catalogue, steps: WorkflowSteps): number {
  return catalogue.steps.filter((s) => s.kind === 'always' || steps[s.id]?.on).length;
}

export type Target = { name: string; state: NodeState | null; offers: boolean; resting?: string };

/** A node whose version of a stage is behind the server's is given no task of it. */
export const offers = (n: RenderNode, stage: string) => n.stages.includes(stage) && !n.behind?.includes(stage);

/** The nodes a step would go to: those it names, or every known one that offers its stage.
    `state` is null for a named node this Studio does not know. */
export function targetsOf(stage: string, named: string[] | null, nodes: RenderNode[]): Target[] {
  const of = (n: RenderNode): Target => ({ name: n.name, state: n.state, offers: offers(n, stage), ...(n.resting && { resting: n.resting }) });
  if (!named) return nodes.filter((n) => offers(n, stage)).map(of);
  return named.map((name) => {
    const n = nodes.find((x) => x.name === name);
    return n ? of(n) : { name, state: null, offers: false };
  });
}

/** Why a step would wait, or null. A busy node counts: it takes the task when it is free. */
export function waitReason(stage: string, named: string[] | null, nodes: RenderNode[]): string | null {
  if (!nodes.some((n) => offers(n, stage)))
    return nodes.some((n) => n.stages.includes(stage))
      ? `Every node that offers ${stage} is older than the server: run the install line again. This step would wait.`
      : `No node this Studio knows offers ${stage}: this step would wait.`;
  const targets = targetsOf(stage, named, nodes).filter((t) => t.offers);
  if (targets.some((t) => !t.resting && (t.state === 'idle' || t.state === 'busy'))) return null;
  const resting = targets.filter((t) => t.resting);
  if (resting.length) return `${resting.map((t) => `${t.name} is resting (${t.resting})`).join(', ')}: this step would wait.`;
  return named
    ? 'None of the chosen nodes can take it now: this step would wait.'
    : `Every node that offers ${stage} is offline or paused: this step would wait.`;
}

/** Ticking a node narrows from "any"; unticking the last one goes back to it, never to nobody. */
/** The note on a step a pass goes without when no node can run it: a splat, and a dense mesh
    beside a fused one (without depth the dense mesh is the mesh, and the pass waits for it). */
export function skipNote(step: string, stage: string, draft: WorkflowSteps, nodes: RenderNode[]): string | null {
  const extra = step === 'splat' || (step === 'dense' && !!draft.fused?.on);
  if (!extra || !draft[step]?.on || !waitReason(stage, draft[step].nodes, nodes)) return null;
  // A resting node is waited for.
  if (targetsOf(stage, draft[step].nodes, nodes).some((t) => t.offers && t.resting)) return null;
  return 'No node can run this now: it is skipped';
}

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

/** A choice's options. One that defaults to nothing keeps "nothing" (the empty string) on offer,
    and a saved value the catalogue does not list still shows, so a select never silently rewrites it. */
/** The port and the lens are shown where the workflow says something of them: an underwater
    workflow has a port, an action camera's a lens. */
export function shownSettings(settings: SettingSpec[], values: Record<string, unknown>): SettingSpec[] {
  return settings.filter((f) => (f.key !== 'port' && f.key !== 'lens') || values[f.key] != null);
}

const CHOICE_WORDS: Record<string, Record<string, string>> = {
  port: { flat: 'Flat', dome: 'Dome', unknown: 'Not sure' },
  lens: { auto: 'Auto', normal: 'Normal', fisheye: 'Fisheye', wide: 'Fisheye' },
  working_size: { '': 'Default', 1600: '1,600 px', 3200: '3,200 px', 4800: '4,800 px', 6400: '6,400 px', full: 'Full size' },
  crop_to_subject: { off: 'Off', on: 'On' }
};
export const choiceWords = (key: string, value: string) => CHOICE_WORDS[key]?.[value] ?? value;
export const SETTING_WHY: Record<string, string> = {
  pairs: 'Every pair of photographs where time allows; in a large set, neighbours and look-alikes.',
  sift: 'Thorough can match harder photographs. It runs without the graphics card, so it takes longer.',
  port: 'A flat port magnifies by about a third under water.',
  working_size: 'A larger size finds more detail and takes more time and memory. Camera positions use features found at up to 3,200 px.',
  crop_to_subject: 'For an object: the dense mesh is cut to the volume the cameras look at. Leave it off for a place. The cut can take the ends of a tall or long object shot from close.'
};

export function choiceOptions(f: SettingSpec, value: string): string[] {
  const all = [...(f.default === null ? [''] : []), ...(f.choices ?? [])];
  return all.includes(value) ? all : [value, ...all];
}

export function usedWords(used: UsedBy, elsewhere = 0): string {
  const n = Object.values(used).flat().length;
  return `used by ${n} ${n === 1 ? 'project' : 'projects'}${elsewhere > 0 ? ` +${elsewhere} in other catalogs` : ''}`;
}

/** A stage's reason that already counts the attempts, so the count is not said twice. */
export const saysAttempt = (reason?: string) => !!reason && /\battempt \d+/.test(reason);

/** A number setting's label, its bounds, and the hint beside it: the range, with the label's unit. */
export function numberField(f: SettingSpec): { label: string; min?: number; max?: number; hint: string } {
  const [label, unit] = f.label.split(', ', 2);
  const { min, max } = f;
  const hint = min === undefined || max === undefined ? (unit ?? '') : `${min} to ${max}${unit ? ` ${unit}` : ''}`;
  return { label, min, max, hint };
}
