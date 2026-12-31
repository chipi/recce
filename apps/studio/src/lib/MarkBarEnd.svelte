<script lang="ts">
  // Marking the two ends of the scale bars by hand (ADR-0051): the marking panel, over the bars'
  // routes. It goes through A, B, then the next bar.
  import { untrack } from 'svelte';
  import { api } from './api.ts';
  import { barEnds, firstEnd, type MarkSource } from './marking.ts';
  import MarkPanel from './MarkPanel.svelte';

  let {
    project,
    start = null,
    onclose,
    onchange
  }: {
    project: string;
    /** The bar to open at. */
    start?: string | null;
    onclose: () => void;
    onchange: () => void;
  } = $props();

  const opened = untrack(() => start);
  const end = (id: string) => id.split('/') as [string, 'a' | 'b'];
  const source: MarkSource = {
    dialog: 'Mark bar ends',
    noun: 'end',
    unlisted: '',
    async list(signal) {
      const { bars } = await api.bars(project, signal);
      return { items: barEnds(bars), first: firstEnd(bars, opened) };
    },
    view: (id, signal) => api.barEnd(project, ...end(id), signal),
    put: (id, mark) => api.putBarEnd(project, ...end(id), mark),
    remove: (id, runId, photoId) => api.removeBarEnd(project, ...end(id), runId, photoId)
  };
</script>

<MarkPanel {project} {source} {onclose} {onchange} />
