// A capture run that nothing ended stays open, and an open run holds its catalog: it cannot be
// moved, switched away from and deleted, and the run cannot be deleted. The Studio can end it.
import type { RunRow } from './api.ts';

/** How often the runs are read again while one is open. */
export const RUNS_EVERY_MS = 15_000;

export const END_ASK =
  'End this run? It takes no more photographs. Those a phone still holds for it are refused: they stay on the phone, marked rejected, and cannot be sent into this run again. A phone still capturing into it has to finish and start a new capture.';

/** An open capture: an import ends its own runs. */
const open = (run: RunRow) => run.ended_at === null && !run.import;

/** Open, and no photograph has just arrived. */
export function mayEnd(run: RunRow | undefined): boolean {
  return !!run && open(run) && !run.receiving;
}

/** The open captures that a list of runs does not show. */
export function openBesides(runs: RunRow[], shown: string[]): RunRow[] {
  return runs.filter((r) => open(r) && !shown.includes(r.run_id));
}

/** Whether to read the runs again: one is open, or the stream knows one the list does not. */
export function watchRuns(runs: RunRow[], streamed: string[]): boolean {
  return runs.some(open) || streamed.some((id) => !runs.some((r) => r.run_id === id));
}
