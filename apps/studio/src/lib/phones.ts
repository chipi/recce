// What the paired phones list and the phone's addresses say (times are epoch seconds).
import type { PairedPhone, PairingStart, PhoneAddress, PhoneReach } from './api.ts';

/** What is listed under a pair code: only what a phone can use. */
export const codeAddresses = (p: PairingStart) => p.usable_addresses ?? p.addresses;

/** Every address but the one shown large. */
export const otherAddresses = (r: PhoneReach) => r.addresses.filter((a) => a.url !== r.recommended?.url);

/** While the Studio itself keeps phones out, a good address only works once that is fixed. */
export const addressMark = (a: PhoneAddress, r: PhoneReach) =>
  !a.works ? 'Does not work' : a.untried ? 'Not tried on an iPhone yet' : r.blockers.length ? 'Works once fixed' : 'Works';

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
