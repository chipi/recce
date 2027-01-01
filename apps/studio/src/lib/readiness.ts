// Readiness stamps (RC-M3, idea 16): what a reconstruction is fit for, each a rule over the
// datasheet with its requirement stated beside it. A rule with nothing to read says unknown; it
// never passes on what Recce did not measure.
import type { Datasheet } from './api.ts';
import type { Scale } from './measure.ts';
import { fromGps } from './stats.ts';

export type Verdict = 'pass' | 'fail' | 'unknown';

export interface Stamp {
  id: string;
  use: string;
  requirement: string;
  verdict: Verdict;
  because: string;
}

/** Share of photographs that must join the model before it can place a robot (the Studio's rule). */
export const LOCALISE_MIN_REGISTERED = 0.9;

interface Registration {
  photos?: number;
  registered?: number;
  components?: number;
  /** A full pass's count of separate pieces. */
  pieces?: number;
  /** Preview with device poses (ADR-0002): the tracks confirm or flag each photograph. */
  flagged?: number;
  unjudgeable?: number;
  /** Photographs whose device pose was untrusted and the images placed; counted in `registered`. */
  placed_by_images?: number;
}

export function stamps(sheet: Datasheet | null, sized: Pick<Scale, 'state' | 'checked' | 'statement' | 'gps'> | null = null): Stamp[] {
  const reg = (sheet?.registration ?? {}) as Registration;
  // The Studio's answer counts the distances a person gave; the datasheet does not hold them.
  const scale = sized?.state ?? sheet?.scale?.state ?? 'unknown';
  const statement = sized?.statement ?? sheet?.scale?.statement;
  const mesh = sheet?.kind === 'full' && (sheet.products ?? []).some((p) => p.kind === 'mesh');

  const web: Stamp = {
    id: 'web',
    use: 'Viewing on the web',
    requirement: 'A mesh from the full pass.',
    verdict: mesh ? 'pass' : 'fail',
    because: mesh
      ? 'The full pass made a mesh.'
      : sheet?.kind === 'full'
        ? 'This full pass made no mesh: add a dense mesh to it.'
        : sheet
          ? 'No full pass mesh yet: the preview has points and a draft surface only.'
          : 'No datasheet yet.'
  };

  let measure: Stamp;
  const base = { id: 'measure', use: 'Measuring', requirement: 'A scale checked against a known length: a scale bar, markers or check points.' };
  if (scale === 'scaled-by-markers' || scale === 'metric-checked' || sized?.checked) {
    measure = { ...base, verdict: 'pass', because: statement ?? 'The scale was checked against a reference.' };
  } else if (scale === 'from-points') {
    measure = { ...base, verdict: 'unknown', because: statement ?? 'Sized from control points, and no point checks it.' };
  } else if (scale === 'from-bars') {
    measure = { ...base, verdict: 'unknown', because: statement ?? 'Sized from a scale bar nothing checked.' };
  } else if (scale === 'from-reference') {
    measure = { ...base, verdict: 'unknown', because: statement ?? 'Sized from a distance nothing checked.' };
  } else if (scale === 'metric-from-priors') {
    const whose = fromGps(sized, sheet) ? "the GPS in the photographs' files" : "the phone's own positions";
    measure = { ...base, verdict: 'unknown', because: `Sizes come from ${whose}; nothing checked them against a reference.` };
  } else if (scale === 'unknown') {
    measure = { ...base, verdict: 'unknown', because: 'The scale has not been read yet.' };
  } else {
    measure = { ...base, verdict: 'fail', because: 'The model has no real size: lengths in it are not metres.' };
  }

  let localise: Stamp;
  const lbase = {
    id: 'localise',
    use: 'Placing a robot in it',
    requirement: `At least ${LOCALISE_MIN_REGISTERED * 100}% of the photographs joined, in one piece, with a real size.`
  };
  if (!reg.photos) {
    localise = { ...lbase, verdict: 'unknown', because: 'No registration counts yet.' };
  } else {
    const share = (reg.registered ?? 0) / reg.photos;
    const pieces = reg.pieces ?? reg.components;
    const judged =
      typeof reg.flagged === 'number' && typeof reg.unjudgeable === 'number'
        ? `${reg.registered ?? 0} of ${reg.photos} photographs ${reg.placed_by_images ? 'confirmed or placed' : 'confirmed'} (${Math.round(share * 100)}%), ${reg.flagged} flagged, ${reg.unjudgeable} not judged`
        : null;
    const pct = judged ?? `${reg.registered ?? 0} of ${reg.photos} photographs joined (${Math.round(share * 100)}%)`;
    if (share < LOCALISE_MIN_REGISTERED) localise = { ...lbase, verdict: 'fail', because: `${pct}.` };
    else if (typeof pieces === 'number' && pieces > 1)
      localise = { ...lbase, verdict: 'fail', because: `${pct}, but in ${pieces} separate pieces.` };
    else if (scale === 'arbitrary') localise = { ...lbase, verdict: 'fail', because: `${pct}, but the model has no real size.` };
    else if (typeof pieces !== 'number')
      localise = { ...lbase, verdict: 'unknown', because: `${pct}; whether they form one piece is not reported for this pass.` };
    else localise = { ...lbase, verdict: 'pass', because: `${pct}, in one piece.` };
  }

  const print: Stamp = {
    id: 'print',
    use: 'Printing in 3D',
    requirement: 'A closed mesh, with no holes.',
    verdict: mesh ? 'unknown' : 'fail',
    because: mesh ? 'Recce does not check yet whether the mesh is closed.' : 'No mesh yet.'
  };

  return [web, measure, localise, print];
}
