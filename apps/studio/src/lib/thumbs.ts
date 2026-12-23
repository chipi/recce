// Photograph thumbnails as object URLs, fetched once each and a few at a time: the timeline, the
// gap cards and the scene all ask for the same ones.
import { api } from './api.ts';

export function thumbCache(projectId: string, parallel = 6) {
  const urls = new Map<string, Promise<string | null>>();
  const queue: (() => void)[] = [];
  let running = 0;

  const next = () => {
    while (running < parallel && queue.length) {
      running += 1;
      queue.shift()!();
    }
  };

  function get(runId: string, photoId: string): Promise<string | null> {
    const key = `${runId}/${photoId}`;
    let p = urls.get(key);
    if (!p) {
      p = new Promise<string | null>((resolve) => {
        queue.push(() =>
          api
            .thumb(projectId, runId, photoId)
            .catch(() => null)
            .then((u) => {
              running -= 1;
              resolve(u);
              next();
            })
        );
        next();
      });
      urls.set(key, p);
    }
    return p;
  }

  function dispose() {
    for (const p of urls.values()) void p.then((u) => u && URL.revokeObjectURL(u));
    urls.clear();
  }

  return { get, dispose };
}

export type ThumbCache = ReturnType<typeof thumbCache>;

/** Attachment: loads the thumbnail as a background image once the element scrolls into view. */
export function lazyThumb(cache: ThumbCache, run: string, photo: string) {
  return (node: HTMLElement) => {
    let done = false;
    const io = new IntersectionObserver(
      (entries) => {
        if (done || !entries.some((e) => e.isIntersecting)) return;
        done = true;
        void cache.get(run, photo).then((u) => {
          if (u) node.style.backgroundImage = `url("${u}")`;
        });
      },
      { rootMargin: '200px' }
    );
    io.observe(node);
    return () => {
      io.disconnect();
      node.style.backgroundImage = '';
    };
  };
}
