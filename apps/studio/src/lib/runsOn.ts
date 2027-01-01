// Which computer a pass runs on: Automatic, or one render node (recon.service.runs_on decides;
// this only words it).
import type { JobStage } from './api.ts';

export const AUTOMATIC = 'auto';

export interface RunsOnOption {
  key: string;
  name: string;
  /** In a few words: free, busy, paused, offline, on battery. */
  state: string;
  /** What of this pass it cannot make and who does. */
  says: string | null;
}

export interface RunsOn {
  /** Empty where there is nothing to choose. */
  options: RunsOnOption[];
  chosen: string;
  /** That the computer chosen before is no longer there. */
  said: string | null;
}

export const optionLabel = (o: RunsOnOption) => `${o.name} · ${o.state}`;

export function notes(found: RunsOn, value: string): string[] {
  const says = found.options.find((o) => o.key === value)?.says;
  return [found.said, says].filter((s): s is string => !!s);
}

/** The line beside a Start that has no control: the remembered computer, nothing on Automatic. */
export function rememberedLine(found: RunsOn | null): string | null {
  const chosen = found?.options.find((o) => o.key === found.chosen);
  return chosen ? `Runs on ${chosen.name}` : null;
}

/** What the request carries; undefined leaves the project's own choice as it is. */
export const choiceToSend = (found: RunsOn | null, value: string) => (found?.options.length ? value : undefined);

/** An addition's sentence without the computers it names: the control says which. */
export const whatOnly = (confirm: string) => confirm.split(' · runs on ')[0];

export const waitsForNode = (stages: JobStage[]) => stages.find((s) => s.waits_for_node)?.waits_for_node ?? null;
