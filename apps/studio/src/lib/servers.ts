// What the pages decide about linked Recce servers (RFC-0021), apart from their markup.
import { formatBytes } from './catalogs.ts';
import type { Login, Deleted, LinkedServer, NodesView, RenderNode, ServerNodes, ServerRole } from './api.ts';

export const INVITATION_PREFIX = 'recce-invite:v1:';

export type Invited = { address: string; code: string; pin: string };

/** `recce-invite:v1:<address>:<code>:<pin>`. The address holds colons and the others none, so the
    line is read from its end. A string says why it is not an invitation. */
export function parseInvitation(line: string): Invited | string {
  const text = line.replace(/\s+/g, '');
  if (!text.startsWith(INVITATION_PREFIX)) return `An invitation starts ${INVITATION_PREFIX}`;
  const parts = text.slice(INVITATION_PREFIX.length).split(':');
  const pin = parts.pop() ?? '';
  const code = parts.pop() ?? '';
  const address = parts.join(':');
  if (!address || !code) return 'The invitation is not whole: paste the line as it was given';
  if (!pin || pin === 'none') return 'The invitation carries no certificate pin';
  if (!address.startsWith('https://') || !pin.startsWith('sha256/')) return 'The invitation is not whole: paste the line as it was given';
  return { address, code, pin };
}

/** The server a workflow runs on: the one it names, else the default. `gone`: it names one that is
    no longer linked. */
export function chosenServer<T extends { id: string; default: boolean }>(servers: T[], named: string | null | undefined): { server: T | null; gone: boolean } {
  const usual = servers.find((s) => s.default) ?? servers[0] ?? null;
  const found = named ? servers.find((s) => s.id === named) : undefined;
  return { server: found ?? usual, gone: !!named && !found && servers.length > 0 };
}

/** That server's nodes; null while nothing is known of them. */
export function nodesOf(view: NodesView | null, named: string | null | undefined): RenderNode[] | null {
  if (!view) return null;
  const { server } = chosenServer<ServerNodes>(view.servers, named);
  return server?.reachable ? server.nodes : null;
}

/** The groups of the Render nodes page: the default server first, then as they were linked. */
export function groups(view: NodesView): ServerNodes[] {
  return [...view.servers].sort((a, b) => Number(b.default) - Number(a.default));
}

export type Actions = { steer: boolean; pair: boolean; invite: boolean; members: boolean; leave: boolean; allowOwner: boolean };

/** What a role is offered on a server; the server refuses the rest whatever is offered. */
export function actionsFor(role: ServerRole): Actions {
  const owner = role === 'owner';
  return { steer: owner, pair: owner, invite: owner, members: owner, leave: !owner, allowOwner: !owner };
}

export const SCORES_HELP = {
  on: 'On, a task goes to the node that would finish it first, and may wait up to 30 s for a faster node that is about to be free.',
  off: 'Off, a task goes to the first free node that can run it, with no wait.'
};

/** What to say when the server did not take the change: only a server started with --no-scores does that. */
export function scoresRefused(asked: boolean, got: boolean): string {
  return asked && !got ? 'This server was started with --no-scores: it stays off until it is started without it.' : '';
}

/** A node's tasks so far; null where the server does not say (a member is not told). */
export function tasksWords(n: RenderNode): string | null {
  if (n.done === undefined) return null;
  return `${n.done} done${n.failed ? `, ${n.failed} failed` : ''}`;
}

export function connectionWords(s: Pick<LinkedServer, 'encrypted' | 'pin'>): string {
  if (!s.encrypted) return 'not encrypted by Recce';
  return s.pin ? `encrypted · pin ${s.pin}` : 'encrypted';
}

export function nodeCounts(nodes: RenderNode[]) {
  const of = (state: string) => nodes.filter((n) => n.state === state).length;
  return { total: nodes.length, idle: of('idle'), busy: of('busy'), paused: of('paused'), offline: of('offline') };
}

export const roleWords: Record<ServerRole, string> = { owner: 'Yours', member: 'Member' };

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;

const UNUSED_DAYS = 30;

/** The logins that hold the owner's rights; a node's is steered on its own card. */
export const ownerStudios = (all: Login[]) => all.filter((l) => l.role === 'studio' && l.member_id === 'owner');

/** A quiet hint for a login nobody has used in a month; null for any other. */
export function unusedWords(l: Pick<Login, 'created_at' | 'last_used' | 'current'>, now = Date.now()): string | null {
  const since = l.last_used ?? l.created_at;
  if (l.current || !since) return null;
  const days = Math.floor((now - Date.parse(since)) / 86_400_000);
  return days > UNUSED_DAYS ? `not used for ${days} days` : null;
}

export const deletedWords = (d: Deleted) => `${count(d.jobs, 'job')}, ${count(d.shares, 'share')} and ${count(d.blobs, 'stored file')} (${formatBytes(d.bytes)})`;

export function freedWords(bytes: number) {
  if (!bytes) return 'Deleted from the server. Nothing else of it was held there.';
  const size = bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`;
  return `Deleted from the server: ${size} freed.`;
}

/** Without a set address the server builds share links from the one it was asked at. */
export const NO_PUBLIC_URL = 'No public address is set: share links start with the address this Studio reaches the server by, so others may not be able to open them.';
