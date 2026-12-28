<script lang="ts">
  import { page } from '$app/state';
  import { onMount, untrack, type Snippet } from 'svelte';
  import { frame } from '#lib/frame.svelte.ts';
  import { ProjectInfo, projectTabs, provideProject } from '#lib/projectContext.svelte.ts';
  import { api } from '#lib/api.ts';
  import { NO_FILTER } from '#lib/library.ts';
  import { lostText } from '#lib/storage.ts';
  import { stripText } from '#lib/passes.ts';
  import Banner from '#lib/ui/Banner.svelte';

  let { id, pass, children }: { id: string; pass: string | null; children: Snippet } = $props();
  // The layout's {#key} makes a new shell for a new id or pass; this one keeps its own.
  const info = new ProjectInfo(untrack(() => id), untrack(() => pass));
  provideProject(info);
  // A Studio without the Library's routes gets no tab for it.
  let library = $state(false);

  onMount(() => {
    const ctrl = new AbortController();
    void info.reload(ctrl.signal);
    if (info.pass) void info.reloadPasses(ctrl.signal);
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
    frame.tabs = projectTabs(id, page.url.pathname, library, info.pass);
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
{#if info.pass}
  <div class="opened">
    <Banner tone="info">
      {stripText(info.passes, info.pass)}
      {#snippet action()}<a class="btn small" href={page.url.pathname}>Back to the newest</a>{/snippet}
    </Banner>
    <div class="rest">{@render children()}</div>
  </div>
{:else}
  {@render children()}
{/if}

<style>
  .opened { height: 100%; min-height: 0; display: flex; flex-direction: column; }
  .rest { flex: 1; min-height: 0; overflow: auto; }
  .lost { list-style: none; margin: 0; padding: var(--sp-2) var(--sp-4); color: var(--warn-ink); font-size: var(--fs-sm); border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
</style>
