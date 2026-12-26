// The send of photographs from the browser's computer, kept outside any page: it goes on while
// the person looks at something else, and only Cancel ends it. One at a time.
import { itemsOf, progressOf, retrying, sendAll, type Chosen, type Item } from './uploading.ts';
import type { UploadAnswer } from './api.ts';

export type Phase = 'idle' | 'sending' | 'stopped' | 'finishing' | 'done';

export interface UploadState {
  phase: Phase;
  projectId: string;
  /** The project's name, for the bar. */
  name: string;
  items: Item[];
  error: string;
}

export interface Done {
  answer: UploadAnswer;
  sent: Chosen[];
  workflow: string;
}

export interface UploadDeps {
  start(projectId: string, items: Item[], workflow: string): Promise<string>;
  send(projectId: string, upload: string, chosen: Chosen, index: number, progress: (bytes: number) => void, signal: AbortSignal): Promise<void>;
  finish(projectId: string, upload: string, partial: boolean, onlyNew: boolean): Promise<UploadAnswer>;
  cancel(projectId: string, upload: string): Promise<unknown>;
  sleep?: (ms: number) => Promise<void>;
}

const said = (e: unknown) => (e as { message?: string })?.message ?? 'the Studio did not answer';

export function uploadJob(deps: UploadDeps) {
  const idle = (error = ''): UploadState => ({ phase: 'idle', projectId: '', name: '', items: [], error });
  let state = idle();
  let chosen: Chosen[] = [];
  let upload = '';
  let workflow = '';
  let onlyNew = true;
  let abort = new AbortController();
  let done: Done | null = null;
  const listeners = new Set<() => void>();
  const tell = () => listeners.forEach((f) => f());
  const to = (change: Partial<UploadState>) => {
    state = { ...state, ...change };
    tell();
  };
  const running = () => state.phase === 'sending' || state.phase === 'stopped' || state.phase === 'finishing';

  async function send() {
    const mine = abort;
    const [project, id] = [state.projectId, upload];
    to({ phase: 'sending', error: '' });
    const outcome = await sendAll(state.items, {
      cancelled: () => mine.signal.aborted,
      sleep: deps.sleep,
      send: (item, progress) =>
        deps.send(project, id, chosen[item.index - 1], item.index, (bytes) => {
          progress(bytes);
          tell();
        }, mine.signal)
    });
    if (mine.signal.aborted) return;
    if (outcome === 'sent') return finish(false);
    to({ phase: 'stopped', error: outcome === 'full' ? "The Studio's disk is full. Free some space, then try again." : '' });
  }

  async function finish(partial: boolean) {
    const mine = abort;
    to({ phase: 'finishing', error: '' });
    try {
      // 503 is another import of this project still running: it ends by itself.
      const answer = await retrying(() => deps.finish(state.projectId, upload, partial, onlyNew), { tries: 60, sleep: deps.sleep, cancelled: () => mine.signal.aborted });
      if (mine.signal.aborted) return;
      upload = '';
      done = { answer, sent: chosen, workflow };
      chosen = [];
      to({ phase: 'done' });
    } catch (e) {
      if (!mine.signal.aborted) to({ phase: 'stopped', error: said(e) });
    }
  }

  return {
    state: () => state,
    running,
    progress: () => progressOf(state.items),
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    /** False when another send is running, or the Studio opens none. */
    async begin(projectId: string, list: Chosen[], options: { name: string; workflow: string; onlyNew: boolean }): Promise<boolean> {
      if (running() || !list.length) return false;
      chosen = list;
      done = null;
      upload = '';
      ({ workflow, onlyNew } = options);
      abort = new AbortController();
      const mine = abort;
      to({ phase: 'sending', projectId, name: options.name, items: itemsOf(list), error: '' });
      let id: string;
      try {
        id = await deps.start(projectId, state.items, workflow);
      } catch (e) {
        if (!mine.signal.aborted) {
          state = idle(said(e));
          tell();
        }
        return false;
      }
      if (mine.signal.aborted) {
        void deps.cancel(projectId, id).catch(() => undefined);
        return false;
      }
      upload = id;
      void send();
      return true;
    },
    retry: () => (state.phase === 'stopped' ? send() : Promise.resolve()),
    finish: (partial: boolean) => (state.phase === 'stopped' ? finish(partial) : Promise.resolve()),
    cancel() {
      abort.abort();
      // Frees what was staged; an upload already gone needs nothing.
      if (upload) void deps.cancel(state.projectId, upload).catch(() => undefined);
      upload = '';
      chosen = [];
      done = null;
      state = idle();
      tell();
    },
    /** The finished send of this project, once: for its page to show what was added. */
    take(projectId: string): Done | null {
      if (state.phase !== 'done' || state.projectId !== projectId || !done) return null;
      const found = done;
      done = null;
      state = idle();
      tell();
      return found;
    },
    forget() {
      if (!running()) {
        done = null;
        state = idle();
        tell();
      }
    }
  };
}
