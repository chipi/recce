// The Studio's routes for a node's commands, a server's late-result window and what a server holds.
import { request } from './api.ts';
import type { CommandKind, Holdings, NodeLimits, Removal, Removed } from './care.ts';

const enc = encodeURIComponent;
const send = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export type ProjectHeld = { servers: { server_id: string; label: string; error: string | null; jobs?: number; shares?: number; bytes?: number }[] };

export const careApi = {
  command: (server: string, node: string, kind: CommandKind, params: Partial<NodeLimits> = {}, stop_task = false) =>
    request<unknown>(`/nodes/${enc(node)}/commands?server=${enc(server)}`, send('POST', { kind, params, stop_task })),
  lateResults: (server: string) => request<{ hours: number }>(`/servers/${enc(server)}/late-results`),
  setLateResults: (server: string, hours: number) => request<{ hours: number }>(`/servers/${enc(server)}/late-results`, send('PUT', { hours })),
  holdings: (server: string, member?: string) => request<Holdings>(`/servers/${enc(server)}/holdings${member ? `?member_id=${enc(member)}` : ''}`),
  remove: (server: string, removal: Removal) => request<Removed>(`/servers/${enc(server)}/holdings/delete`, send('POST', removal)),
  projectHoldings: (project: string) => request<ProjectHeld>(`/projects/${enc(project)}/holdings`),
  removeProjectHoldings: (project: string, shares: boolean, dry_run: boolean) =>
    request<Removed>(`/projects/${enc(project)}/holdings/delete`, send('POST', { shares, dry_run }))
};
