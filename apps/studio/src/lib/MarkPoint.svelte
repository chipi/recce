<script lang="ts">
  // Marking a surveyed point by hand in the photographs (ADR-0050): the marking panel, over the
  // marking routes of the surveyed points and no other.
  import { api } from './api.ts';
  import { firstToMark, pointItems, type MarkSource } from './marking.ts';
  import MarkPanel from './MarkPanel.svelte';

  let {
    project,
    start = null,
    onclose,
    onchange
  }: {
    project: string;
    start?: string | null;
    onclose: () => void;
    /** A mark was made or removed. */
    onchange: () => void;
  } = $props();

  const source: MarkSource = {
    dialog: 'Mark points',
    noun: 'point',
    unlisted: 'No role yet',
    async list(signal) {
      const { points } = await api.marksOverview(project, signal);
      return { items: pointItems(points), first: firstToMark(points) };
    },
    view: (label, signal) => api.marksPoint(project, label, signal),
    put: (label, mark) => api.putMark(project, { label, ...mark }),
    remove: (label, runId, photoId) => api.removeMark(project, label, runId, photoId)
  };
</script>

<MarkPanel {project} {source} {start} {onclose} {onchange} />
