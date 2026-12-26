<script lang="ts">
  import { page } from '$app/state';
  import { onMount, untrack, type Snippet } from 'svelte';
  import { frame } from '#lib/frame.svelte.ts';
  import { ProjectInfo, projectTabs, provideProject } from '#lib/projectContext.svelte.ts';
  import { api } from '#lib/api.ts';
  import { NO_FILTER } from '#lib/library.ts';
  import { lostText } from '#lib/storage.ts';
  import Banner from '#lib/ui/Banner.svelte';

  let { id, children }: { id: string; children: Snippet } = $props();
  // The layout's {#key} makes a new shell for a new id; this one keeps its own.
  const info = new ProjectInfo(untrack(() => id));
  provideProject(info);
  // A Studio without the Library's routes gets no tab for it.
  let library = $state(false);

  onMount(() => {
    const ctrl = new AbortController();
    void info.reload(ctrl.signal);
    api.photos(info.id, NO_FILTER, 0, 1, ctrl.signal).then(
      (l) => (library = Array.isArray(l.photos)),
      () => undefined
    );
    return () => {
      ctrl.abort();
      frame.tabs = [];
    };
  });
  $effect(() => {
    frame.tabs = projectTabs(id, page.url.pathname, library);
  });
</script>

{#if info.error}
  <Banner>
    The project did not load: {info.error}
    {#snippet action()}<button class="btn small" onclick={() => info.reload()}>Try again</button>{/snippet}
  </Banner>
{/if}
{#if info.detail?.lost?.length}
  <ul class="lost" aria-label="Reconstructions that are lost">
    {#each lostText(info.detail.lost) as line}<li>{line}</li>{/each}
  </ul>
{/if}
{@render children()}

<style>
  .lost { list-style: none; margin: 0; padding: var(--sp-2) var(--sp-4); color: var(--warn-ink); font-size: var(--fs-sm); border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
</style>
