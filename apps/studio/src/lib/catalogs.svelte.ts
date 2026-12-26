// The Studio's catalogs and which one is open, shared by the bar, Settings and Projects.
// A Studio without /catalogs leaves `view` null and every surface as it was.
import { api, ApiError, subscribeStudio, type CatalogsView } from './api.ts';
import { markOpen, reason } from './catalogs.ts';
import { job } from './uploads.svelte.ts';

export const catalogs = $state<{ view: CatalogsView | null; generation: number; refused: string; switching: boolean }>({
  view: null,
  /** Goes up when another catalog opens: what was loaded belongs to the old one. */
  generation: 0,
  refused: '',
  switching: false
});

export function openName(): string {
  return catalogs.view?.catalogs.find((c) => c.id === catalogs.view?.open)?.name ?? '';
}

// Only the newest answer counts: a list asked for before a switch must not undo it.
let asked = 0;

function take(view: CatalogsView) {
  if (catalogs.view && catalogs.view.open !== view.open) catalogs.generation += 1;
  catalogs.view = view;
}

export async function loadCatalogs(): Promise<'ok' | 'absent' | 'failed'> {
  const turn = ++asked;
  try {
    const view = await api.catalogs();
    if (turn === asked) take(view);
    return 'ok';
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 404)) return 'failed';
    if (turn === asked) catalogs.view = null;
    return 'absent';
  }
}

export async function openCatalog(id: string) {
  const name = catalogs.view?.catalogs.find((c) => c.id === id)?.name ?? id;
  catalogs.refused = '';
  // The send is into the open catalog: another one would break it.
  if (job.running()) {
    catalogs.refused = `“${name}” was not opened: photographs are being sent to “${job.state().name}”. Let the send end, or cancel it, first.`;
    return;
  }
  catalogs.switching = true;
  try {
    const view = await api.openCatalog(id);
    asked += 1;
    take(view);
  } catch (e) {
    catalogs.refused = `“${name}” was not opened: ${reason(e)}`;
    await loadCatalogs();
  } finally {
    catalogs.switching = false;
  }
}

/** Loads the list and follows the Studio's events; returns a stop function. */
export function followCatalogs(): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let unsubscribe: (() => void) | undefined;
  async function start(delay: number) {
    const got = await loadCatalogs();
    if (stopped) return;
    if (got === 'failed') timer = setTimeout(() => void start(Math.min(delay * 2, 30000)), delay);
    if (got !== 'ok') return;
    let connected = false;
    unsubscribe = subscribeStudio({
      event: (e) => {
        if (e.type !== 'catalog_opened' || !catalogs.view) return;
        const { id } = e.data as { id: string };
        if (id !== catalogs.view.open) take(markOpen(catalogs.view, id));
        void loadCatalogs();
      },
      state: (on) => {
        // A reconnect may have missed a switch.
        if (on && connected) void loadCatalogs();
        if (on) connected = true;
      }
    });
  }
  void start(1000);
  return () => {
    stopped = true;
    clearTimeout(timer);
    unsubscribe?.();
  };
}
