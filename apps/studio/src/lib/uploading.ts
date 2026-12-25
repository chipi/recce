// Sending photographs from the browser's own computer (RC-05): what is taken, a few files at a
// time, and what happens when the Studio is busy, full or gone.

export const SUFFIXES = ['.jpg', '.jpeg', '.png', '.heic', '.hif', '.nef', '.arw', '.raf', '.cr2', '.cr3', '.dng', '.orf', '.rw2', '.pef', '.rwl', '.srw', '.3fr', '.gpr'];
export const MAX_BYTES = 200 * 1024 * 1024;
export const VIDEO_SUFFIXES = ['.mp4', '.mov', '.m4v', '.mkv', '.avi'];
export const VIDEO_MAX_BYTES = 8 * 1024 ** 3;
export const isVideo = (name: string) => VIDEO_SUFFIXES.some((s) => name.toLowerCase().endsWith(s));

export type Chosen<F = File> = { file: F; path: string };
export type Skipped = { path: string; why: string };
type FileLike = { name: string; size: number };

/** The photographs and videos among what was chosen, in path order, and why each other file is left. */
export function sieve<F extends FileLike>(chosen: Chosen<F>[]): { take: Chosen<F>[]; skipped: Skipped[] } {
  const take: Chosen<F>[] = [];
  const skipped: Skipped[] = [];
  for (const c of [...chosen].sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0))) {
    const name = c.file.name.toLowerCase();
    const why = c.path.split('/').some((part) => part.startsWith('.'))
      ? 'hidden'
      : !SUFFIXES.some((s) => name.endsWith(s)) && !isVideo(name)
        ? 'not a photograph or a video'
        : !c.file.size
          ? 'empty'
          : c.file.size > (isVideo(name) ? VIDEO_MAX_BYTES : MAX_BYTES)
            ? `larger than ${isVideo(name) ? '8 GB' : '200 MB'}`
            : '';
    if (why) skipped.push({ path: c.path, why });
    else take.push(c);
  }
  return { take, skipped };
}

// The entry interface of a drop, as far as it is used.
export type Entry = {
  name: string;
  isFile: boolean;
  isDirectory: boolean;
  file?: (done: (f: File) => void, failed: (e: unknown) => void) => void;
  createReader?: () => { readEntries: (done: (all: Entry[]) => void, failed: (e: unknown) => void) => void };
};

/** Every file of the dropped entries, folders walked. What cannot be read is left out. */
export async function walkEntries(entries: Entry[], under = ''): Promise<Chosen[]> {
  const out: Chosen[] = [];
  for (const entry of entries) {
    const path = under + entry.name;
    if (entry.isFile && entry.file) {
      const file = await new Promise<File | null>((resolve) => entry.file!(resolve, () => resolve(null)));
      if (file) out.push({ file, path });
    } else if (entry.isDirectory && entry.createReader) {
      const reader = entry.createReader();
      // A reader hands a folder out in parts, and an empty part ends it.
      for (;;) {
        const part = await new Promise<Entry[]>((resolve) => reader.readEntries(resolve, () => resolve([])));
        if (!part.length) break;
        out.push(...(await walkEntries(part, `${path}/`)));
      }
    }
  }
  return out;
}

/** The largest file read into memory to be hashed: the browser has no hash that takes a file in
 * parts. */
export const HASH_MAX_BYTES = 512 * 1024 * 1024;

type Digest = Pick<SubtleCrypto, 'digest'> | undefined;

/** A file's SHA-256, one file at a time whatever is being sent; null where the page has no
 * `crypto.subtle` (plain HTTP from another computer) or the file is too large to hold. */
export function fileHasher(subtle: Digest) {
  let turn: Promise<unknown> = Promise.resolve();
  return (file: Pick<Blob, 'size' | 'arrayBuffer'>): Promise<string | null> => {
    if (!subtle || file.size > HASH_MAX_BYTES) return Promise.resolve(null);
    const mine = turn.then(async () => {
      try {
        const digest = await subtle.digest('SHA-256', await file.arrayBuffer());
        return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
      } catch {
        return null;
      }
    });
    turn = mine;
    return mine;
  };
}

/** How many of the files an upload added arrived with no hash to check them against. */
export function unverified(answer: { items: { index: number | null; status: string }[]; already_indices?: number[]; deleted_indices?: number[] }): number {
  const left = new Set([...(answer.already_indices ?? []), ...(answer.deleted_indices ?? [])]);
  return answer.items.filter((i) => i.status === 'unverified' && !(i.index !== null && left.has(i.index))).length;
}

export type ItemState = 'waiting' | 'sending' | 'sent' | 'failed';
export type Item = { index: number; name: string; bytes: number; state: ItemState; done: number; error?: string };

export function itemsOf(take: Chosen<FileLike>[]): Item[] {
  return take.map((c, i) => ({ index: i + 1, name: c.file.name, bytes: c.file.size, state: 'waiting', done: 0 }));
}

export type Outcome = 'sent' | 'partial' | 'full' | 'cancelled';
export type SendOptions = {
  send: (item: Item, progress: (bytes: number) => void) => Promise<void>;
  parallel?: number;
  tries?: number;
  sleep?: (ms: number) => Promise<void>;
  cancelled?: () => boolean;
};

type Refusal = { status?: number; retryAfter?: number; message?: string };
const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
// No status is a request that got no answer.
const again = (status?: number) => status === undefined || status === 0 || status === 503;

/** Run `work`, again after a busy Studio or a lost connection, a few times. */
export async function retrying<T>(work: () => Promise<T>, { tries = 5, sleep = wait, cancelled = () => false }: Pick<SendOptions, 'tries' | 'sleep' | 'cancelled'> = {}): Promise<T> {
  for (let n = 1; ; n += 1) {
    try {
      return await work();
    } catch (err) {
      const why = err as Refusal;
      if (n >= tries || cancelled() || !again(why.status)) throw err;
      await sleep((why.retryAfter ?? Math.min(2 ** (n - 1), 15)) * 1000);
    }
  }
}

/** Send what is not yet sent: called again after a failure, it takes up where it stopped. A full
 * disk (507) ends it; one file refused does not. */
export async function sendAll(items: Item[], options: SendOptions): Promise<Outcome> {
  const { send, parallel = 3, cancelled = () => false } = options;
  const todo = items.filter((i) => i.state !== 'sent');
  for (const item of todo) Object.assign(item, { state: 'waiting', done: 0, error: undefined });
  let next = 0;
  let full = false;
  async function worker() {
    while (next < todo.length && !full && !cancelled()) {
      const item = todo[next++];
      item.state = 'sending';
      try {
        await retrying(() => send(item, (bytes) => (item.done = Math.min(bytes, item.bytes))), options);
        item.state = 'sent';
        item.done = item.bytes;
      } catch (err) {
        const why = err as Refusal;
        if (why.status === 507) full = true;
        item.state = 'failed';
        item.done = 0;
        item.error = why.message ?? 'not sent';
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(parallel, todo.length) }, worker));
  if (cancelled()) return 'cancelled';
  if (full) return 'full';
  return items.every((i) => i.state === 'sent') ? 'sent' : 'partial';
}

export function progressOf(items: Item[]) {
  const total = items.reduce((n, i) => n + i.bytes, 0);
  const done = items.reduce((n, i) => n + i.done, 0);
  const count = (s: ItemState) => items.filter((i) => i.state === s).length;
  return { total, done, share: total ? done / total : 0, sent: count('sent'), failed: count('failed') };
}
