<script lang="ts">
  import { page } from '$app/state';
  import { onMount, untrack, type Snippet } from 'svelte';
  import { frame } from '#lib/frame.svelte.ts';
  import { ProjectInfo, projectTabs, provideProject } from '#lib/projectContext.svelte.ts';

  let { id, children }: { id: string; children: Snippet } = $props();
  // The layout's {#key} makes a new shell for a new id; this one keeps its own.
  const info = new ProjectInfo(untrack(() => id));
  provideProject(info);

  onMount(() => {
    const ctrl = new AbortController();
    void info.reload(ctrl.signal);
    return () => {
      ctrl.abort();
      frame.tabs = [];
    };
  });
  $effect(() => {
    frame.tabs = projectTabs(id, page.url.pathname);
  });
</script>

{@render children()}
