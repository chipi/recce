// Whether the setup after the first start is on screen (the layout shows it over the page).
import { api, type SetupView } from './api.ts';
import { loadComputer } from './programs.svelte.ts';

export const setup = $state<{ open: boolean; again: boolean; checked: boolean; view: SetupView | null }>({ open: false, again: false, checked: false, view: null });

export async function checkSetup() {
  try {
    // Which steps the setup shows depends on it.
    await loadComputer();
    const view = await api.setup();
    setup.view = view;
    if (view.needed && !setup.open) {
      setup.again = false;
      setup.open = true;
    }
  } catch {
    // A Studio without the route, or a token that is refused, offers nothing.
  }
  setup.checked = true;
}

export async function runSetupAgain() {
  setup.view = await api.setupReset();
  setup.again = true;
  setup.open = true;
}
