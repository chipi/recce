// A print at scale 1:N of the real thing, told before it is made: the model's own extents at its scale.

export const RATIOS = [1, 10, 20, 50, 100];
/** As the Studio refuses them (recon.export). */
const MIN_PRINT_MM = 10;
const MAX_PIECES = 200;

export interface Extents {
  bbox_min?: number[];
  bbox_max?: number[];
}

export function parseRatio(text: string): number | null {
  const n = /^\s*\d{1,5}\s*$/.test(text) ? Number(text) : 0;
  return n >= 1 && n <= 10000 ? n : null;
}

function bed(text: string): number[] | null {
  const sides = text.toLowerCase().split('x').map(Number);
  return sides.length === 3 && sides.every((s) => s >= 10) ? sides : null;
}

/** `factor` is metres per model unit; `wallMm` the shell's wall, 0 for a solid print. */
export function trueSize(mesh: Extents | undefined, factor: number | null, ratio: number | null, bedText: string, wallMm: number) {
  const { bbox_min: a, bbox_max: b } = mesh ?? {};
  if (!a || !b || a.length < 3 || b.length < 3 || factor === null || ratio === null) return null;
  const mm = [0, 1, 2].map((i) => ((b[i] - a[i]) * factor * 1000) / ratio);
  const longest = Math.max(...mm);
  const sides = bed(bedText);
  const pieces = sides ? mm.reduce((n, side, i) => n * Math.max(1, Math.ceil((side + wallMm) / sides[i])), 1) : 1;
  const whole = (v: number) => (v < 10 ? v.toFixed(1) : String(Math.round(v)));
  const text =
    `1:${ratio} gives ${mm.map(whole).join(' × ')} mm` +
    (wallMm ? `, plus the ${wallMm} mm wall` : '') +
    (pieces > 1 ? `; it is cut into ${pieces} pieces for your bed` : '');
  let problem = '';
  if (longest < MIN_PRINT_MM) problem = `At 1:${ratio} it would be ${whole(longest)} mm long: choose a smaller number, the least print is ${MIN_PRINT_MM} mm.`;
  else if (pieces > MAX_PIECES) problem = `This bed would cut it into ${pieces} pieces, more than ${MAX_PIECES}: choose a larger number.`;
  return { mm, pieces, text, problem };
}
