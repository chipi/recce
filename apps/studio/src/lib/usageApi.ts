// The Studio's routes over a linked server's usage records and queue.
import { request } from './api.ts';
import type { CountedMember, QueueSettings, Usage } from './usage.ts';

const at = (id: string) => `/servers/${encodeURIComponent(id)}`;

export const usageApi = {
  usage: (id: string, by: string, from?: string) => request<Usage>(`${at(id)}/usage?${new URLSearchParams({ by, ...(from ? { from } : {}) })}`),
  limits: (id: string, member: string, changes: { weight?: number; max_running_jobs?: number | null }) =>
    request<CountedMember>(`${at(id)}/members/${encodeURIComponent(member)}`, { method: 'PATCH', body: JSON.stringify(changes) }),
  queueSettings: (id: string) => request<QueueSettings>(`${at(id)}/queue`),
  setQueueSettings: (id: string, settings: QueueSettings) => request<QueueSettings>(`${at(id)}/queue`, { method: 'PUT', body: JSON.stringify(settings) })
};
