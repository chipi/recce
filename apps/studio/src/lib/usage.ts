// What members used of a server's nodes, and where a member stands in its queue (RFC-0021
// sections 3 and 5): the answers' shapes and what the pages make of them.
import { formatBytes } from './catalogs.ts';
import type { Member, QueuedTask, RenderNode } from './api.ts';

export type Sums = { attempts: number; jobs: number; wall_s: number; input_bytes: number; output_bytes: number };
export type UsageRow = Sums & { member_id: string; member: string; month?: string; stage?: string };
export type Usage = { totals: Sums; rows: UsageRow[] };
/** A member as a server with usage records lists it; an older one sends none of these. */
export type CountedMember = Member & { weight?: number; max_running_jobs?: number | null; usage_month?: Sums } & Partial<Caps>;
/** What a member may take of the server; an older one sends none of these. Null: the server's default. */
export type Caps = { max_stored_gb: number | null; max_open_jobs: number | null; limits: { max_stored_gb: number | null; max_open_jobs: number | null }; stored_bytes: number; open_jobs: number };
export type MemberChanges = { weight?: number; max_running_jobs?: number | null; max_stored_gb?: number | null; max_open_jobs?: number | null };

export const takenWords = (m: { stored_bytes: number; open_jobs: number }) => `${formatBytes(m.stored_bytes)} stored · ${count(m.open_jobs, 'unfinished job')}`;
export type QueueSettings = { window_hours: number; owner_hours: { from: string; to: string } | null };
export type StandingTask = QueuedTask & { standing?: string };
export type WarnedNode = RenderNode & { warning?: string };

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;

export function durationWords(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  if (seconds < 3570) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

export const sumsWords = (s: Sums) => `${durationWords(s.wall_s)} · ${count(s.jobs, 'job')} · ${formatBytes(s.input_bytes)} in · ${formatBytes(s.output_bytes)} out`;

export const memberName = (m: { member_id: string; name?: string; member?: string }) => (m.member_id === 'owner' ? 'Owner' : (m.name ?? m.member ?? m.member_id));

/** `2026-12` as a person reads it. */
export const monthWords = (month: string) => new Date(`${month}-01T00:00:00Z`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });

/** The first instant of the current month, as the server's months are counted (UTC). */
export const monthStart = (now = new Date()) => `${now.toISOString().slice(0, 7)}-01`;

export type MonthUse = { month: string; wall_s: number; share: number; stages: UsageRow[] };
export type MemberUse = { id: string; name: string; wall_s: number; months: MonthUse[] };

/** Rows by month and stage as each member's months, newest first; `share` is a month's wall time
    against the largest month of anyone, so that the bars compare. */
export function byMember(rows: UsageRow[]): MemberUse[] {
  const members = new Map<string, MemberUse>();
  for (const r of rows) {
    const m = members.get(r.member_id) ?? { id: r.member_id, name: memberName(r), wall_s: 0, months: [] };
    members.set(r.member_id, m);
    let month = m.months.find((x) => x.month === r.month);
    if (!month) m.months.push((month = { month: r.month!, wall_s: 0, share: 0, stages: [] }));
    month.stages.push(r);
    month.wall_s += r.wall_s;
    m.wall_s += r.wall_s;
  }
  const most = Math.max(0, ...[...members.values()].flatMap((m) => m.months.map((x) => x.wall_s)));
  for (const m of members.values()) {
    m.months.sort((a, b) => b.month.localeCompare(a.month));
    for (const month of m.months) {
      month.share = most ? month.wall_s / most : 0;
      month.stages.sort((a, b) => b.wall_s - a.wall_s);
    }
  }
  return [...members.values()].sort((a, b) => b.wall_s - a.wall_s);
}

/** Whether a queued stage's reason says it waits, rather than only what was tried before. */
export const saysWaiting = (reason?: string) => !!reason && /^(waiting:|\d+ tasks? of other members ahead)/.test(reason);

/** The server's own words on why a member's tasks wait, each once. */
export function standingLines(queue: StandingTask[]): string[] {
  return [...new Set(queue.map((q) => q.standing ?? q.reason).filter((s): s is string => !!s))];
}
