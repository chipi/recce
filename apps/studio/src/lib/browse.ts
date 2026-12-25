// The folder browser on the Studio's computer, apart from its markup.
import type { ImportPlace } from './api.ts';

export type At = { root: string; rel: string };
type Counted = { photographs: number; raw: number; videos?: number; not_supported?: number; complete?: boolean };

export const LAST_KEY = 'recce.studio.import.last';

export function loadLast(store: Pick<Storage, 'getItem'> | undefined): At | null {
  try {
    const found = JSON.parse(store?.getItem(LAST_KEY) ?? 'null');
    return typeof found?.root === 'string' && typeof found?.rel === 'string' ? { root: found.root, rel: found.rel } : null;
  } catch {
    return null;
  }
}

export function saveLast(store: Pick<Storage, 'setItem'> | undefined, at: At) {
  try {
    store?.setItem(LAST_KEY, JSON.stringify(at));
  } catch {
    /* storage unavailable: the choice lives for this page only */
  }
}

/** Where to open: a card that is there, else where the person was, else the first place. */
export function startAt(places: ImportPlace[], last: At | null): At | null {
  const there = places.filter((p) => !p.state);
  const card = there.find((p) => p.kind === 'card');
  // Inside the same card, the folder left is kept.
  if (card) return last?.root === card.root ? last : { root: card.root, rel: card.rel };
  if (last && there.some((p) => p.root === last.root)) return last;
  const first = there.find((p) => p.kind === 'home') ?? there[0];
  return first ? { root: first.root, rel: first.rel } : null;
}

/** The place in the rail that holds `at`: the one with the longest path at or above it. */
export function placeOf(places: ImportPlace[], at: At | null): ImportPlace | undefined {
  if (!at) return undefined;
  return places
    .filter((p) => p.root === at.root && (p.rel === '' || at.rel === p.rel || at.rel.startsWith(`${p.rel}/`)))
    .sort((a, b) => b.rel.length - a.rel.length)[0];
}

/** The trail from the place's root to here; each step is a folder to go back to. */
export function crumbs(rootLabel: string, rel: string): { label: string; rel: string }[] {
  const parts = rel.split('/').filter(Boolean);
  return [{ label: rootLabel, rel: '' }, ...parts.map((label, i) => ({ label, rel: parts.slice(0, i + 1).join('/') }))];
}

export const join = (rel: string, name: string) => (rel ? `${rel}/${name}` : name);

/** A folder's photographs and videos in words. "+" where the count stopped short. */
export function countText({ photographs, raw, videos = 0, not_supported = 0, complete = true }: Counted): string {
  const others = not_supported ? `${not_supported}${complete ? '' : '+'} not supported` : '';
  if (!photographs && !videos) return [complete ? 'no photographs' : 'not counted', others].filter(Boolean).join(', ');
  const more = complete ? '' : '+';
  const other = photographs - raw;
  const clips = videos ? `${videos}${more} ${videos === 1 && complete ? 'video' : 'videos'}` : '';
  return [other ? `${other}${more} JPEG` : '', raw ? `${raw}${more} RAW` : '', clips, others].filter(Boolean).join(', ');
}

export function addText(n: number, complete = true, videos = 0): string {
  const many = (count: number, word: string) => `${count}${complete ? '' : '+'} ${count === 1 && complete ? word : `${word}s`}`;
  const parts = [n ? many(n, 'photograph') : '', videos ? many(videos, 'video') : ''].filter(Boolean);
  return parts.length ? `Add ${parts.join(' and ')}` : 'Add photographs';
}

/** A video's duration as a camera shows it: minutes and seconds, hours when there are any. */
export function durationText(seconds: number): string {
  const s = Math.round(seconds);
  const two = (v: number) => String(v).padStart(2, '0');
  const [h, m] = [Math.floor(s / 3600), Math.floor(s / 60) % 60];
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

/** What an import left where it was, in words; empty when it left nothing. */
export function skippedText({ already = 0, deleted = 0 }: { already?: number; deleted?: number }) {
  return {
    already: already ? `${already} already here` : '',
    deleted: deleted ? `${deleted} skipped: deleted earlier` : ''
  };
}
