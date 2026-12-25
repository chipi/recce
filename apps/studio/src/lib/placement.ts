// What a full pass says it left out: the datasheet's `registration`, in one line.

/** Below this share of its photographs placed, a pass failed at its job (the engine's own rule). */
export const LOW_SHARE = 0.8;

export interface Placed {
  photos?: number;
  registered?: number;
  share?: number;
}

export function placementLine(reg: Placed | undefined): { text: string; tone: 'warn' | 'err' } | null {
  const share = reg?.share;
  if (typeof share !== 'number' || share >= 1 || typeof reg?.photos !== 'number' || typeof reg.registered !== 'number') return null;
  const left = reg.photos - reg.registered;
  return {
    text: `${reg.registered} of ${reg.photos} photographs placed; ${left} ${left === 1 ? 'was' : 'were'} not`,
    tone: share < LOW_SHARE ? 'err' : 'warn'
  };
}

export const placedLow = (share: number | null | undefined) => typeof share === 'number' && share < LOW_SHARE;
