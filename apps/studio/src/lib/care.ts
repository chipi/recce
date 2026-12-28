// What the pages say of a render node's disk and of what a server holds, apart from their markup.
import { formatBytes } from './catalogs.ts';
import { ago } from './phones.ts';

export type NodeLimits = { keep_results_h: number; cache_max_gb: number; cache_max_days: number; memory_gb?: number | null; threads?: number | null };
export type Holds = {
  cache_bytes: number;
  cache_cap_bytes: number;
  cache_entries: number;
  results: number;
  results_bytes: number;
  results_oldest_s: number | null;
  leftover_tasks: number;
  disk_free_bytes: number;
  running: boolean;
  limits: NodeLimits;
  /** Folders kept of failed tasks; absent or null from a node that does not say. */
  diagnosis?: number | null;
  diagnosis_bytes?: number | null;
  /** Since the node looked. */
  age_s: number;
};
export type CommandKind = 'clear_cache' | 'reset' | 'set_limits';
export type NodeCommand = {
  id: string;
  kind: CommandKind;
  asked_s: number;
  state: 'waiting' | 'done' | 'refused';
  ended_s: number | null;
  freed_bytes: number | null;
  reason: string | null;
};

export const NO_COMMANDS = "This node's build does not take commands: update it.";

const agoS = (seconds: number, now = Date.now() / 1000) => ago(now - seconds, now);

export function holdsRows(h: Holds): [string, string][] {
  const waiting = h.results ? `${h.results}, ${formatBytes(h.results_bytes)}${h.results_oldest_s ? `, the oldest from ${agoS(h.results_oldest_s)}` : ''}` : 'none';
  const rows: [string, string][] = [
    ['Cache', `${formatBytes(h.cache_bytes)} of ${formatBytes(h.cache_cap_bytes)}`],
    ['Results waiting', waiting],
    ['Disk free', formatBytes(h.disk_free_bytes)]
  ];
  if (h.leftover_tasks) rows.push(['Left over', `${h.leftover_tasks} task folder${h.leftover_tasks === 1 ? '' : 's'}`]);
  return rows;
}

const DONE: Record<CommandKind, string> = { clear_cache: 'Cache cleared', reset: 'Node reset', set_limits: 'Limits set' };
const ASKED: Record<CommandKind, string> = { clear_cache: 'Clear cache', reset: 'Reset', set_limits: 'New limits' };

export function commandWords(c: NodeCommand): string {
  if (c.state === 'waiting') return `${ASKED[c.kind]}: waiting for the node, asked ${agoS(c.asked_s)}`;
  if (c.state === 'refused') return `${ASKED[c.kind]} was not done: ${c.reason ?? 'the node did not say why'}`;
  const freed = c.freed_bytes ? `: ${formatBytes(c.freed_bytes)} freed` : '';
  return `${DONE[c.kind]}${freed}, ${agoS(c.ended_s ?? 0)}${c.reason ? `. ${c.reason}` : ''}`;
}

/** What a reset removes, said before it is confirmed. */
export function resetList(h: Holds | undefined, stopTask: boolean): string[] {
  const out = [h ? `Every downloaded input in the cache (${formatBytes(h.cache_bytes)})` : 'Every downloaded input in the cache'];
  if (h?.leftover_tasks) out.push(`${h.leftover_tasks} left-over task folder${h.leftover_tasks === 1 ? '' : 's'}`);
  if (h?.diagnosis) out.push(`${h.diagnosis} folder${h.diagnosis === 1 ? '' : 's'} kept to diagnose failed tasks (${formatBytes(h.diagnosis_bytes ?? 0)})`);
  out.push('Results the server will never take: cancelled, deleted, taken over or too old. A result it can still take is sent first, and kept if it cannot be sent yet');
  if (stopTask) out.push('The running task is stopped, and the job it belongs to is cancelled');
  return out;
}

export type LimitsForm = { keep: number; cacheGb: number; days: number };
export const formOf = (l: NodeLimits): LimitsForm => ({ keep: l.keep_results_h, cacheGb: l.cache_max_gb, days: l.cache_max_days });

/** Why the figures cannot be set, by the bounds the Studio, the server and the node share. */
export function limitsProblem(f: LimitsForm, h: Holds): string {
  if (!Number.isInteger(f.keep) || f.keep < 1 || f.keep > 336) return 'Results are kept from 1 to 336 hours.';
  const room = Math.floor((h.disk_free_bytes + h.cache_bytes) / 1e9);
  if (!(f.cacheGb >= 0) || f.cacheGb > room) return `The cache takes from 0 to ${room} GB on this node's disk.`;
  if (!Number.isInteger(f.days) || f.days < 0 || f.days > 90) return 'The age limit is 1 to 90 days, or 0 for none.';
  return '';
}

/** Only what was changed travels. */
export function changedLimits(f: LimitsForm, was: NodeLimits): Partial<NodeLimits> {
  const out: Partial<NodeLimits> = {};
  if (f.keep !== was.keep_results_h) out.keep_results_h = f.keep;
  if (f.cacheGb !== was.cache_max_gb) out.cache_max_gb = f.cacheGb;
  if (f.days !== was.cache_max_days) out.cache_max_days = f.days;
  return out;
}

export type HeldJob = {
  job_id: string;
  state: string;
  created_at: string;
  ended_at: string | null;
  input_bytes: number;
  output_bytes: number;
  only_bytes: number;
  /** Null or absent where the server does not say. */
  photos?: number | null;
  project?: { state: 'here' | 'gone' | 'unknown'; id: string | null; name: string | null };
};
export type HeldShare = { handle: string; share_id?: string; bytes: number; views: number; reach: string | null; created_at: string | null; project?: { id: string; name: string } };
export type Deletion = { at: string; by: string; of: string; what: 'jobs' | 'shares' | 'uploads'; count: number; bytes: number };
export type HeldMember = { member_id: string; name: string; jobs: number; shares: number; bytes: number };
export type Holdings = {
  member_id: string;
  jobs: HeldJob[];
  shares: HeldShare[];
  uploads: { count: number; bytes: number; oldest_s: number | null };
  bytes: number;
  disk_free_bytes: number;
  deletions: Deletion[];
  members?: HeldMember[];
};
export type Removal = { jobs?: string[]; shares?: string[]; older_than_days?: number; uploads?: boolean; everything?: boolean; confirm?: string; member_id?: string; dry_run: boolean };
export type Removed = { jobs: number; shares: number; uploads: number; cancelled: number; freed_bytes: number };

export type JobFilter = { project: string; state: string; olderThanDays: number };
export const NO_FILTER: JobFilter = { project: '', state: '', olderThanDays: 0 };

/** The choices of the project filter: each project once, then "project gone". */
export function projectChoices(jobs: HeldJob[]): { id: string; label: string }[] {
  const named = new Map<string, string>();
  for (const j of jobs) if (j.project?.state === 'here') named.set(j.project.id!, j.project.name!);
  const out = [...named].map(([id, label]) => ({ id, label }));
  if (jobs.some((j) => j.project?.state === 'gone')) out.push({ id: 'gone', label: 'Project gone' });
  return out;
}

export function filtered(jobs: HeldJob[], f: JobFilter, now = Date.now()): HeldJob[] {
  return jobs.filter(
    (j) =>
      (!f.project || (f.project === 'gone' ? j.project?.state === 'gone' : j.project?.id === f.project && j.project.state === 'here')) &&
      (!f.state || (f.state === 'finished' ? j.ended_at !== null : f.state === 'unfinished' ? j.ended_at === null : j.state === f.state)) &&
      (!f.olderThanDays || (j.ended_at !== null && now - Date.parse(j.ended_at) > f.olderThanDays * 86_400_000))
  );
}

export function projectWords(j: HeldJob): string {
  const p = j.project;
  if (!p) return j.job_id;
  if (p.state === 'here') return p.name!;
  // A server this Studio joined holds no name: the id and the size of the set tell jobs apart.
  const photos = j.photos ? `, ${many(j.photos, 'photograph')}` : '';
  const named = p.name ? ` (was ${p.name})` : `${p.id ? `: ${p.id}` : ''}${photos}`;
  return p.state === 'gone' ? `Project gone${named}` : `Not known while a catalog cannot be read${named}`;
}

const many = (n: number, one: string, more = `${one}s`) => `${n} ${n === 1 ? one : more}`;

function parts(r: Removed): string {
  return [r.jobs && many(r.jobs, 'job'), r.shares && many(r.shares, 'share link'), r.uploads && many(r.uploads, 'unused upload')].filter(Boolean).join(', ');
}

/** What the confirmation says goes, from the server's own count. */
export function confirmWords(r: Removed): string {
  if (!parts(r)) return 'Nothing matches: nothing would be deleted.';
  const stops = r.cancelled ? ` ${many(r.cancelled, 'job')} still running or waiting will be cancelled.` : '';
  return `This deletes ${parts(r)} from the server and frees ${formatBytes(r.freed_bytes)}.${stops} Your projects and their results in the catalog stay.`;
}

export function removedWords(r: Removed): string {
  return parts(r) ? `Deleted ${parts(r)}: ${formatBytes(r.freed_bytes)} freed.` : 'Nothing was left to delete.';
}

export function deletionWords(d: Deletion, now = Date.now()): string {
  const what = { jobs: 'job', shares: 'share link', uploads: 'unused upload' }[d.what];
  const whose = d.by === d.of ? '' : ` of ${d.of}`;
  return `${ago(Date.parse(d.at) / 1000, now / 1000)}: ${d.by} deleted ${many(d.count, what)}${whose}, ${formatBytes(d.bytes)}`;
}
