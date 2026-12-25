<script lang="ts">
  // What became of one video: the frames taken, and how they were chosen.
  import type { VideoRead } from './api.ts';
  import { videoWords } from './importing.ts';
  import Icon from './Icon.svelte';
  import FilmStrip from 'phosphor-svelte/lib/FilmStripIcon';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  let { video }: { video: VideoRead } = $props();
  const words = $derived(videoWords(video));
</script>

<div class="video">
  <p class="head"><Icon of={FilmStrip} /><span class="name mono">{video.name}</span><span class="faint">{words.state}</span></p>
  {#if words.kept}<p>{words.kept}</p>{/if}
  <p class="note">Frames chosen: {words.settings}.</p>
  {#if words.defaults}<p class="note">{words.defaults}</p>{/if}
  {#if words.reason}<p class="warnline"><Icon of={Warning} />{words.reason}</p>{/if}
</div>

<style>
  .video { display: grid; gap: var(--sp-1); font-size: var(--fs-sm); min-width: 0; }
  .video p { margin: 0; }
  .head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-1) var(--sp-3); }
  .name { min-width: 0; overflow-wrap: anywhere; }
  .warnline { display: flex; align-items: flex-start; gap: var(--sp-2); color: var(--warn-ink); line-height: 1.45; }
</style>
