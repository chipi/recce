<script lang="ts">
  // In place of the open catalog's pages while it moves.
  import type { Move } from './api.ts';
  import { kindLabel, phaseText, progressShare, timeLeft } from './storage.ts';
  import Page from './ui/Page.svelte';

  let { move }: { move: Move } = $props();
</script>

<Page title="The catalog is moving" lede="Its projects are back when the move ends.">
  <p role="status"><b>{kindLabel(move.kind)}: {phaseText(move)}</b> <span class="faint">{timeLeft(move.seconds_left)}</span></p>
  <progress max="1" value={progressShare(move)} aria-label="Progress"></progress>
  <p><a class="btn" href="/settings#catalogs">Show the move in Settings</a></p>
</Page>

<style>
  progress { width: min(480px, 100%); height: 12px; accent-color: var(--accent-ink); }
</style>
