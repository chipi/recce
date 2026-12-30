// Which result the Live page's numbers come from: the finished full pass when it is current, else
// the preview. Every count on the page reads this one answer, so that no two can disagree.

export interface PassPhotographs {
  made_at: string | null;
  /** Photographs the project holds. */
  stored: number;
  sent: number;
  /** Absent, here and per run, for a pass at the device's own poses: it matched nothing. */
  placed?: number;
  added: number;
  removed: number;
  runs: { run_id: string; sent: number; placed?: number }[];
  /** `said`: why, in one sentence; absent where the pass says nothing. */
  unplaced: { run_id: string; photo_id: string; name: string; why?: string | null; best_inliers?: number | null; said?: string }[];
  /** Placed with relaxed thresholds; absent from a Studio's older answer. */
  relaxed?: { run_id: string; photo_id: string }[];
}

export interface Unplaced {
  run_id?: string;
  photo_id: string;
  name?: string;
  reason?: string;
  detail?: string;
  said?: string;
}

export interface PreviewCounts {
  received: number;
  placed: number;
  byDevice: number;
  confirmed: number;
  reprojection: number | null;
  runs: { id: string; placed: number; confirmed: number }[];
  unplaced: Unplaced[];
}

export type Source = 'pass' | 'preview';
export type PassState = 'current' | 'stale' | 'none';

export interface Results extends Omit<PreviewCounts, 'runs'> {
  source: Source;
  pass: PassState;
  /** Why the full pass's numbers are not shown, when there is a pass to show. */
  note: string;
  runs: { id: string; placed: number; of: number | null; confirmed: number }[];
}

/** `arrived`: photographs received since the pass's numbers were read. */
export function passState(pass: PassPhotographs | null, arrived: number): PassState {
  if (!pass) return 'none';
  return pass.added + arrived > 0 || pass.removed > 0 ? 'stale' : 'current';
}

function changes(added: number, removed: number) {
  return [
    added ? `${added} ${added === 1 ? 'photograph' : 'photographs'} added` : '',
    removed ? `${removed} deleted or rejected` : ''
  ]
    .filter(Boolean)
    .join(', ');
}

const staleNote = (added: number, removed: number) => `The full pass is out of date: ${changes(added, removed)} since. These numbers are the preview's.`;

/** `opened`: the pass was asked for by name, so its numbers are shown whatever changed since. */
export function results(preview: PreviewCounts, pass: PassPhotographs | null, choice: Source | null, arrived: number, opened = false): Results {
  const state = opened && pass ? 'current' : passState(pass, arrived);
  // A preview that placed nothing has no numbers to offer instead, even beside an older pass.
  const only = preview.placed === 0 && !!pass?.placed;
  if (pass && pass.placed !== undefined && (only || opened || (state === 'current' && choice !== 'preview'))) {
    return {
      source: 'pass',
      pass: state,
      note: state === 'stale' ? `The full pass is out of date: ${changes(pass.added + arrived, pass.removed)} since. There is no live preview to count instead.` : '',
      received: Math.max(preview.received, pass.stored),
      placed: pass.placed,
      byDevice: 0,
      confirmed: 0,
      reprojection: null,
      runs: pass.runs.map((r) => ({ id: r.run_id, placed: r.placed ?? 0, of: r.sent, confirmed: 0 })),
      unplaced: pass.unplaced
    };
  }
  return {
    ...preview,
    source: 'preview',
    pass: state,
    note: pass && state === 'stale' ? staleNote(pass.added + arrived, pass.removed) : '',
    runs: preview.runs.map((r) => ({ ...r, of: null }))
  };
}

export function sourceLabel(source: Source, madeAt: string | null | undefined) {
  if (source === 'preview') return 'Preview';
  if (!madeAt) return 'Full pass';
  const at = new Date(madeAt);
  const day = at.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  const time = at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  return `Full pass · ${day} ${time}`;
}

/** What the "Next capture" panel says of its source where the preview advises beside a full pass.
    Empty where there is no full pass. */
export const adviceNote = (pass: unknown) => (pass ? 'From the preview' : '');

/** Whether what to photograph is the preview's gap list and advice: without a full pass, while
    photographs are newer than the pass, or when the preview's numbers are asked for. Otherwise it
    is "Before the next pass" alone. */
export function previewAdvises(of: { stands: boolean; noPreview: boolean; named: boolean; pass: PassPhotographs | null; arrived: number; choice: Source | null }) {
  if (of.named || of.noPreview) return false;
  return !of.stands || (of.pass?.added ?? 0) + of.arrived > 0 || of.choice === 'preview';
}
