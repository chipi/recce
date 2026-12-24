// What the paired phones list says (times are epoch seconds).
import type { PairedPhone } from './api.ts';

const SPANS: [string, number][] = [['year', 31_536_000], ['month', 2_592_000], ['day', 86_400], ['hour', 3600], ['minute', 60]];

export function ago(at: number, now = Date.now() / 1000): string {
  for (const [unit, s] of SPANS) {
    const n = Math.floor((now - at) / s);
    if (n >= 1) return `${n} ${unit}${n === 1 ? '' : 's'} ago`;
  }
  return 'just now';
}

/** A pairing kept before dates were recorded has none. */
export const pairedWords = (p: PairedPhone, now?: number) => (p.paired_at === null ? 'paired, date not recorded' : `paired ${ago(p.paired_at, now)}`);

export const usedAgoWords = (p: PairedPhone, now?: number) => (p.last_used_at === null ? 'never used' : `last used ${ago(p.last_used_at, now)}`);
