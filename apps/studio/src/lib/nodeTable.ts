// What the Render nodes page works out from a server's nodes and queue, apart from its markup:
// the pipeline's counts, which nodes need something, and the table's order and filters.
import { formatBytes } from './catalogs.ts';
import { offers } from './workflows.ts';
import type { NodeState, QueuedTask } from './api.ts';
import type { WarnedNode } from './usage.ts';

/** The full pass in order: what each stage makes, and which products need it. */
export const PIPELINE = [
  { stage: 'mesh/tsdf', name: 'Surface from depth', what: 'Fuse the depth into a surface', product: 'Textured mesh' },
  { stage: 'mesh/textured', name: 'Textured mesh', what: 'Paint it from the photographs', product: 'Textured mesh' },
  { stage: 'sfm/colmap', name: 'Camera model', what: 'Camera model from the photographs', product: 'Dense mesh, splat' },
  { stage: 'mesh/openmvs', name: 'Dense mesh', what: 'Dense mesh (OpenMVS)', product: 'Dense mesh' },
  { stage: 'splat/brush', name: 'Gaussian splat', what: 'Gaussian splat (Brush, GPU)', product: 'Splat' },
  { stage: 'datasheet/full', name: 'Datasheet', what: 'The datasheet', product: 'Every pass' }
] as const;

export const stageName = (stage: string) => PIPELINE.find((p) => p.stage === stage)?.name ?? stage;

// A node reports free bytes only, not its disk's size, so "nearly full" is a fixed floor.
export const DISK_LOW_BYTES = 10e9;

export function agoWords(seconds: number): string {
  return seconds < 60 ? `${Math.round(seconds)} s ago` : seconds < 3600 ? `${Math.round(seconds / 60)} min ago` : `${Math.round(seconds / 3600)} h ago`;
}

const many = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;
const online = (n: WarnedNode) => !n.resting && (n.state === 'idle' || n.state === 'busy');

export type PipelineCell = (typeof PIPELINE)[number] & {
  busy: number;
  free: number;
  /** Offering the stage and not able to take it: offline, paused, resting or older than the server. */
  out: number;
  waiting: number;
  runners: string[];
  /** `full`: no node is free and work waits for one; `busy`: none is free and nothing waits. */
  kind: 'ok' | 'busy' | 'full' | 'gap';
  line: string;
};

export function pipelineCells(nodes: WarnedNode[], queue: QueuedTask[]): PipelineCell[] {
  return PIPELINE.map((p) => {
    const offering = nodes.filter((n) => n.stages.includes(p.stage));
    const able = offering.filter((n) => online(n) && offers(n, p.stage));
    const busy = able.filter((n) => n.state === 'busy').length;
    const free = able.length - busy;
    const out = offering.length - able.length;
    const older = offering.some((n) => online(n) && !offers(n, p.stage));
    const waiting = queue.filter((q) => q.stage === p.stage).length;
    const resting = offering.some((n) => n.resting && offers(n, p.stage));
    let line: string;
    if (!able.length) line = resting ? 'every node is resting' : older ? 'only nodes older than the server' : 'no node online';
    else if (!free) line = waiting ? `${busy} busy, none free: work waits` : `${busy} busy, none free`;
    else line = busy ? `${free} free · ${busy} busy` : `${free} free`;
    if (able.length && out) line += ` · ${out} out`;
    return {
      ...p,
      busy,
      free,
      out,
      waiting,
      runners: able.map((n) => n.name),
      kind: !able.length ? 'gap' : free ? 'ok' : waiting ? 'full' : 'busy',
      line
    };
  });
}

/** The node's build is not what it would be if the install line were run now. */
export const isBehind = (n: WarnedNode, studioBuild: string | null) =>
  !!n.behind?.length || !!(studioBuild && n.machine.build && n.machine.build !== studioBuild);

/** `behind`: the stages the reason that starts with `BEHIND` names. */
export type Attention = { id: string; name: string; tone: 'bad' | 'warn'; reasons: string[]; behind: string[] };

export const BEHIND = 'Older than the server for: ';

export function attention(nodes: WarnedNode[], studioBuild: string | null, canPair: boolean): Attention[] {
  const out: Attention[] = [];
  for (const n of nodes) {
    const reasons: string[] = [];
    if (n.state === 'offline') reasons.push(`Offline: last seen ${agoWords(n.last_seen_s)}`);
    if (n.state === 'paused') reasons.push('Paused');
    if (n.marked_down) reasons.push(n.marked_down.words);
    if (n.behind?.length) reasons.push(`${BEHIND}${n.behind.join(', ')}`);
    if (studioBuild && n.machine.build && n.machine.build !== studioBuild) reasons.push(`Build ${n.machine.build}, this Studio ships ${studioBuild}`);
    if (n.holds && n.holds.disk_free_bytes < DISK_LOW_BYTES) reasons.push(`Disk nearly full: ${formatBytes(n.holds.disk_free_bytes)} free`);
    if (n.holds?.results) reasons.push(`${many(n.holds.results, 'result')} waiting that could not be sent`);
    if (n.holds?.leftover_tasks) reasons.push(`${many(n.holds.leftover_tasks, 'left-over task folder')}`);
    if (n.warning) reasons.push(n.warning);
    if (n.keep_note) reasons.push(`Keeps results longer than the server takes them: ${n.keep_note}`);
    if (n.role === null && canPair) reasons.push('Paired before roles: run the install line again to renew its pairing');
    if (reasons.length) out.push({ id: n.id, name: n.name, tone: n.state === 'offline' || n.marked_down ? 'bad' : 'warn', reasons, behind: n.behind ?? [] });
  }
  return out.sort((a, b) => Number(b.tone === 'bad') - Number(a.tone === 'bad') || a.name.localeCompare(b.name));
}

export const doingWords = (n: WarnedNode) => (n.task ? `${stageName(n.task.stage)} · ${n.task.job_id}` : '');

export type SortKey = 'name' | 'state' | 'doing' | 'stages' | 'memory' | 'disk' | 'build' | 'seen';
export type Sort = { key: SortKey; dir: 'asc' | 'desc' };

export const COLUMNS: { key: SortKey; label: string; right?: boolean }[] = [
  { key: 'name', label: 'Node' },
  { key: 'state', label: 'State' },
  { key: 'doing', label: 'Doing' },
  { key: 'stages', label: 'Stages' },
  { key: 'memory', label: 'Memory', right: true },
  { key: 'disk', label: 'Disk free', right: true },
  { key: 'build', label: 'Build' },
  { key: 'seen', label: 'Last seen', right: true }
];

export const nextSort = (was: Sort, key: SortKey): Sort => ({ key, dir: was.key === key && was.dir === 'asc' ? 'desc' : 'asc' });

const STATE_ORDER: Record<NodeState, number> = { busy: 0, idle: 1, paused: 2, offline: 3 };

/** Null is "not known" and sorts last whichever way the column runs. */
function valueOf(n: WarnedNode, key: SortKey): string | number | null {
  switch (key) {
    case 'name': return n.name;
    case 'state': return STATE_ORDER[n.state];
    case 'doing': return doingWords(n) || null;
    case 'stages': return n.stages.length;
    case 'memory': return n.memory_gb;
    case 'disk': return n.holds?.disk_free_bytes ?? null;
    case 'build': return n.machine.build ?? null;
    case 'seen': return n.last_seen_s;
  }
}

const compare = (a: string | number, b: string | number) =>
  typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), undefined, { numeric: true });

export function sortNodes(nodes: WarnedNode[], sort: Sort): WarnedNode[] {
  const way = sort.dir === 'asc' ? 1 : -1;
  return [...nodes].sort((a, b) => {
    const x = valueOf(a, sort.key);
    const y = valueOf(b, sort.key);
    const first = x === null || y === null ? Number(x === null) - Number(y === null) : compare(x, y) * way;
    return first || compare(a.name, b.name);
  });
}

export type NodeFilter = { text: string; state: NodeState | ''; stage: string; attention: boolean };
export const NO_NODE_FILTER: NodeFilter = { text: '', state: '', stage: '', attention: false };

export function filterNodes(nodes: WarnedNode[], f: NodeFilter, needing: ReadonlySet<string>): WarnedNode[] {
  const text = f.text.trim().toLowerCase();
  return nodes.filter(
    (n) =>
      (!text || [n.name, n.task?.job_id ?? '', doingWords(n)].some((s) => s.toLowerCase().includes(text))) &&
      (!f.state || n.state === f.state) &&
      (!f.stage || n.stages.includes(f.stage)) &&
      (!f.attention || needing.has(n.id))
  );
}

export type Square = { stage: string; kind: 'none' | 'offers' | 'running' | 'behind'; title: string };

export function squares(n: WarnedNode): Square[] {
  return PIPELINE.map((p) => {
    const kind = n.task?.stage === p.stage ? 'running' : !n.stages.includes(p.stage) ? 'none' : n.behind?.includes(p.stage) ? 'behind' : 'offers';
    const words = { none: 'not offered', offers: 'offers', running: 'running now', behind: 'offers, older than the server' }[kind];
    return { stage: p.stage, kind, title: `${p.name}: ${words}` };
  });
}

export const squaresWords = (n: WarnedNode) =>
  squares(n)
    .filter((s) => s.kind !== 'none')
    .map((s) => s.title)
    .join(', ') || 'no pipeline stage';
