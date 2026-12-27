<script lang="ts">
  // The pictures without camera data that are not the size of the others: which a full pass
  // leaves out, with "Include", and which of those already in the project look the same.
  import { api } from './api.ts';
  import { plain } from './errors.ts';
  import { keyOf, strayLine, type PhotoKey, type Strays } from './library.ts';
  import Banner from './ui/Banner.svelte';

  let { project, strays, onchange }: { project: string; strays: Strays | undefined; onchange: () => unknown } = $props();
  let error = $state('');

  async function include(photos: PhotoKey[]) {
    error = '';
    try {
      await api.includePhotos(project, photos.map(({ run_id, photo_id }) => ({ run_id, photo_id })));
      await onchange();
    } catch (e) {
      error = `Not included: ${plain(e)}`;
    }
  }
</script>

{#if strays?.left_out.length}
  <Banner tone="info">
    <p>{strayLine('left_out', strays.left_out)}</p>
    <ul>
      {#each strays.left_out as s (keyOf(s))}
        <li><span class="mono">{s.name}</span> <button type="button" class="btn small" onclick={() => include([s])}>Include</button></li>
      {/each}
    </ul>
  </Banner>
{/if}
{#if strays?.suggested.length}
  <Banner tone="info">
    <p>{strayLine('suggested', strays.suggested)}</p>
    <p class="mono">{strays.suggested.map((s) => s.name).join(', ')}</p>
  </Banner>
{/if}
{#if error}<Banner tone="warn" ondismiss={() => (error = '')}>{error}</Banner>{/if}

<style>
  ul { list-style: none; margin: var(--sp-1) 0 0; padding: 0; display: grid; gap: var(--sp-1); }
  p, li { overflow-wrap: anywhere; }
</style>
