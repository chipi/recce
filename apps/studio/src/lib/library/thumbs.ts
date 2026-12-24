// Thumbnails for the virtual grid: fetched with the token, the last asked first (that is what is on
// screen), dropped from the queue when their cell scrolls away, and only so many kept.
import { api } from '../api.ts';

const KEEP = 900;
const PARALLEL = 8;

type Entry = { url?: string; users: Set<(url: string) => void>; loading?: boolean };

export function thumbLoader() {
  const cache = new Map<string, Entry>();
  const queue: string[] = [];
  let running = 0;
  let disposed = false;

  function next() {
    while (!disposed && running < PARALLEL && queue.length) {
      const path = queue.pop()!;
      const entry = cache.get(path);
      if (!entry || entry.url || entry.loading) continue;
      if (!entry.users.size) {
        cache.delete(path);
        continue;
      }
      entry.loading = true;
      running += 1;
      api
        .thumbAt(path)
        .then((blob) => {
          if (disposed) return;
          entry.url = URL.createObjectURL(blob);
          for (const show of entry.users) show(entry.url);
          evict();
        })
        .catch(() => void cache.delete(path))
        .finally(() => {
          entry.loading = false;
          running -= 1;
          next();
        });
    }
  }

  function evict() {
    for (const [path, entry] of cache) {
      if (cache.size <= KEEP) return;
      if (entry.users.size || !entry.url) continue;
      URL.revokeObjectURL(entry.url);
      cache.delete(path);
    }
  }

  return {
    /** Attachment: the thumbnail as the element's background. */
    show(path: string) {
      return (node: HTMLElement) => {
        const put = (url: string) => (node.style.backgroundImage = `url("${url}")`);
        let entry = cache.get(path);
        if (entry) cache.delete(path);
        else entry = { users: new Set() };
        cache.set(path, entry);
        entry.users.add(put);
        if (entry.url) put(entry.url);
        else if (!entry.loading) {
          queue.push(path);
          next();
        }
        return () => {
          entry.users.delete(put);
          node.style.backgroundImage = '';
        };
      };
    },
    dispose() {
      disposed = true;
      for (const e of cache.values()) if (e.url) URL.revokeObjectURL(e.url);
      cache.clear();
    }
  };
}

export type ThumbLoader = ReturnType<typeof thumbLoader>;
