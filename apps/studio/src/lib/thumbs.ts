// Photograph thumbnails as object URLs, fetched once each and a few at a time: the timeline, the
// gap cards and the scene all ask for the same ones.
import { api } from './api.ts';

export function thumbCache(
  projectId: string,
  parallel = 6,
  load: (run: string, photo: string) => Promise<string | null> = (run, photo) => api.thumb(projectId, run, photo)
) {
  const urls = new Map<string, Promise<string | null>>();
  const queue: (() => void)[] = [];
  let running = 0;

  const next = () => {
    while (running < parallel && queue.length) {
      running += 1;
      queue.shift()!();
    }
  };

  /** The thumbnail turned clockwise by `turn` degrees (a portrait photograph stands up). */
  async function rotated(url: string | null, turn: number): Promise<string | null> {
    if (!url || !turn) return url;
    try {
      const bmp = await createImageBitmap(await (await fetch(url)).blob());
      const side = turn % 180 !== 0;
      const canvas = document.createElement('canvas');
      canvas.width = side ? bmp.height : bmp.width;
      canvas.height = side ? bmp.width : bmp.height;
      const g = canvas.getContext('2d')!;
      g.translate(canvas.width / 2, canvas.height / 2);
      g.rotate((turn * Math.PI) / 180);
      g.drawImage(bmp, -bmp.width / 2, -bmp.height / 2);
      const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, 'image/jpeg', 0.9));
      return blob ? URL.createObjectURL(blob) : url;
    } catch {
      return url;
    }
  }

  function get(runId: string, photoId: string, turn = 0): Promise<string | null> {
    if (turn) {
      const key = `${runId}/${photoId}@${turn}`;
      let p = urls.get(key);
      if (!p) {
        p = get(runId, photoId).then((u) => rotated(u, turn));
        urls.set(key, p);
      }
      return p;
    }
    const key = `${runId}/${photoId}`;
    let p = urls.get(key);
    if (!p) {
      p = new Promise<string | null>((resolve) => {
        queue.push(() =>
          load(runId, photoId)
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
export function lazyThumb(cache: ThumbCache, run: string, photo: string, turn = 0) {
  return (node: HTMLElement) => {
    let done = false;
    const io = new IntersectionObserver(
      (entries) => {
        if (done || !entries.some((e) => e.isIntersecting)) return;
        done = true;
        void cache.get(run, photo, turn).then((u) => {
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
