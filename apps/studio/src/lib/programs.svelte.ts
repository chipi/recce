// The pass that waits for a program, and the state of this computer's own node.
import { api, type NeededProgram, type ThisComputer } from './api.ts';
import { neededBy } from './programs.ts';

/** `again` sends the very same pass. It is dropped with the dialog: nothing starts later by itself. */
export const waiting = $state<{ ask: { needed: NeededProgram[]; again: () => unknown } | null }>({ ask: null });

/** True when the refusal was for programs the person can download now: the dialog asks. */
export function askFor(error: unknown, again: () => unknown): boolean {
  const needed = neededBy(error);
  if (needed) waiting.ask = { needed, again };
  return !!needed;
}

export const dropAsk = () => (waiting.ask = null);

export const computer = $state<{ view: ThisComputer | null }>({ view: null });

export async function loadComputer() {
  try {
    computer.view = await api.thisComputer();
  } catch {
    // A Studio without the route, or a token that may not ask, computes nothing to say.
  }
}

export async function askComputer(action: 'retry' | 'enable') {
  computer.view = await (action === 'retry' ? api.retryThisComputer() : api.enableThisComputer());
}

/** Looks often while it starts, seldom once it stands; returns a stop function. */
export function followComputer(): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  async function look() {
    await loadComputer();
    const c = computer.view;
    // Without local compute there is nothing that changes.
    if (stopped || !c || c.reason === 'not_requested') return;
    timer = setTimeout(look, c.state === 'starting' ? 2000 : 10000);
  }
  void look();
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}
