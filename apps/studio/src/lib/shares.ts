// What the Shares page asks the Studio service for, and how a share's expiry and views read.
import type { Share } from './api.ts';

export type ShareKind = 'anonymous' | 'protected';
export interface ShareOptions {
  kind?: ShareKind;
  password?: string;
  /** Days the link works; absent or null means it never expires. */
  lifetimeDays?: number | null;
}

/** The lifetimes the create form offers. */
export const LIFETIMES: { label: string; days: number | null }[] = [
  { label: 'Never', days: null },
  { label: '1 day', days: 1 },
  { label: '7 days', days: 7 },
  { label: '30 days', days: 30 }
];

/** The POST body: a password only goes with a protected share, a lifetime only when one is set. */
export function shareBody(o: ShareOptions = {}): Record<string, unknown> {
  const kind = o.kind ?? 'anonymous';
  const body: Record<string, unknown> = { kind };
  if (kind === 'protected') body.password = o.password ?? '';
  if (o.lifetimeDays) body.expires_in_s = Math.round(o.lifetimeDays * 86400);
  return body;
}

/** The server's rule, so the form can say so before a request: 8 to 256 characters. */
export function passwordProblem(password: string): string | null {
  if (password.length < 8) return 'Use at least 8 characters.';
  if (password.length > 256) return 'Use at most 256 characters.';
  return null;
}

export function kindLabel(kind: string): string {
  if (kind === 'anonymous') return 'Anyone with the link';
  if (kind === 'protected') return 'Needs a password';
  return kind.replaceAll('_', ' ');
}

/** "never", "expired", or the time left in the largest whole unit. */
export function expiryText(s: Pick<Share, 'expires_at' | 'expired'>, now = Date.now()): string {
  if (!s.expires_at) return 'Never';
  const left = new Date(s.expires_at).getTime() - now;
  if (s.expired || left <= 0) return 'Expired';
  const mins = Math.floor(left / 60000);
  if (mins < 1) return 'Under a minute left';
  if (mins < 60) return `${mins} min left`;
  const hours = Math.floor(mins / 60);
  if (hours < 48) return `${hours} h left`;
  return `${Math.floor(hours / 24)} days left`;
}

/** "12 views", "1 view", or "unknown" when the server did not say. */
export function viewsText(views: number | null | undefined): string {
  if (views == null) return 'Unknown';
  return `${views} ${views === 1 ? 'view' : 'views'}`;
}
