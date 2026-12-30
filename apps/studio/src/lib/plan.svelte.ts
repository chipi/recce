// What the cards of the panel and the marks in the view share.
import type { NextPass } from './nextPass.ts';

export class PlanState {
  block = $state.raw<NextPass | null>(null);
  /** The person's own choice of the Plan switch; null until made. */
  choice = $state<boolean | null>(null);
  all = $state(false);
  /** The task under the pointer or with the keyboard. */
  lifted = $state<string | null>(null);
  /** The task the view flew to; `n` counts, so that the same one is flown to again. */
  chosen = $state.raw<{ id: string; n: number } | null>(null);

  choose(id: string) {
    this.choice = true;
    this.chosen = { id, n: (this.chosen?.n ?? 0) + 1 };
  }
}
