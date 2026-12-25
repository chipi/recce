// The Studio's routes over a linked server's usage records and queue.
import { request } from './api.ts';
import type { CountedMember, MemberChanges, QueueSettings, Usage } from './usage.ts';

const at = (id: string) => `/servers/${encodeURIComponent(id)}`;

export const usageApi = {
  usage: (id: string, by: string, from?: string) => request<Usage>(`${at(id)}/usage?${new URLSearchParams({ by, ...(from ? { from } : {}) })}`),
  limits: (id: string, member: string, changes: MemberChanges) =>
    request<CountedMember>(`${at(id)}/members/${encodeURIComponent(member)}`, { method: 'PATCH', body: JSON.stringify(changes) }),
  reinvite: (id: string, member: string, address: string) =>
    request<{ line: string; expires_at: string }>(`${at(id)}/invitations`, { method: 'POST', body: JSON.stringify({ member_id: member, address }) }),
  queueSettings: (id: string) => request<QueueSettings>(`${at(id)}/queue`),
  setQueueSettings: (id: string, settings: QueueSettings) => request<QueueSettings>(`${at(id)}/queue`, { method: 'PUT', body: JSON.stringify(settings) })
};
