// The one send from this computer, as the pages and the bar see it.
import { api } from './api.ts';
import { uploadJob } from './uploadJob.ts';
import { fileHasher } from './uploading.ts';

const sha256 = fileHasher(globalThis.crypto?.subtle);

export const job = uploadJob({
  start: async (projectId, items, workflow) =>
    (
      await api.startUpload(projectId, {
        device: 'Browser',
        workflow: workflow ? { id: workflow } : undefined,
        items: items.map(({ index, name, bytes }) => ({ index, name, bytes }))
      })
    ).run_id,
  send: async (projectId, upload, { file }, index, progress, signal) =>
    api.sendUpload(projectId, upload, file, file.name, index, await sha256(file), progress, signal),
  finish: (projectId, upload, partial, onlyNew) => api.finishUpload(projectId, upload, partial, onlyNew),
  cancel: (projectId, upload) => api.cancelUpload(projectId, upload)
});

let version = $state(0);
job.subscribe(() => (version += 1));

/** The send as it is now: read in a template or a derived value, it is read again as it changes.
    The items are copies, so that a list of them is drawn again too. */
export function sending() {
  void version;
  const state = job.state();
  return { ...state, items: state.items.map((i) => ({ ...i })), running: job.running(), progress: job.progress() };
}
