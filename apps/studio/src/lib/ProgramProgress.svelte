<script lang="ts">
  import type { Program } from './api.ts';
  import { progressShare, progressWords } from './programs.ts';

  let { download, title }: { download: NonNullable<Program['download']>; title: string } = $props();
  const share = $derived(progressShare(download));
</script>

<div class="progress">
  <p class="note mono" aria-live="polite">{progressWords(download)}</p>
  <progress aria-label={`${title}: ${download.phase}`} value={share ?? undefined} max="1"></progress>
</div>

<style>
  .progress { display: grid; gap: var(--sp-1); }
  progress { appearance: none; width: 100%; height: 4px; border: 0; border-radius: 2px; overflow: hidden; background: var(--bg-field); }
  progress::-webkit-progress-bar { background: var(--bg-field); }
  progress::-webkit-progress-value { background: linear-gradient(90deg, var(--accent), var(--new)); }
  progress::-moz-progress-bar { background: var(--accent); }
  progress:indeterminate { background: linear-gradient(90deg, var(--bg-field), var(--accent), var(--bg-field)); background-size: 200% 100%; animation: run 1.2s linear infinite; }
  progress:indeterminate::-webkit-progress-bar { background: transparent; }
  @keyframes run { from { background-position: 200% 0; } to { background-position: 0 0; } }
</style>
