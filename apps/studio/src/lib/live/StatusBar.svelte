<script lang="ts">
  // The status bar (RC-M1): the engine connection, what works offline, the latest numbers.
  import type { ProjectStore } from '../project.svelte.ts';
  import { rebuildWords } from '../stats.ts';
  import Icon from '../Icon.svelte';
  import ArrowsClockwise from 'phosphor-svelte/lib/ArrowsClockwiseIcon';
  let { store }: { store: ProjectStore } = $props();
  const s = $derived(store.s);
  // Numbers from a lost connection are stale: the warning alone stays then.
  const rebuilding = $derived(store.connected ? s.rebuilding : null);
</script>

<footer class="status" aria-live="polite">
  <span class={['conn', store.connected ? 'ok' : 'warn']}><i class="dot"></i><span class={[rebuilding && 'brief']}>{store.connected ? 'Studio engine live' : 'Reconnecting to the Studio engine'}</span></span>
  {#if rebuilding}<span class="rebuild"><Icon of={ArrowsClockwise} />{rebuildWords(rebuilding)}</span>{/if}
  {#if !store.connected && store.loaded}<span class="faint wide">The scene keeps what arrived; it catches up when the engine is back.</span>{/if}
  {#if s.runsEnded}<span>{s.runsEnded} {s.runsEnded === 1 ? 'run' : 'runs'} ended</span>{/if}
  {#if s.surface}<span>Surface <span class="mono">v{s.surface.version}</span></span>{/if}
  {#if store.latPlaced}<span>Placed in <span class="mono">{Math.round(store.latPlaced.median)} ms</span> <span class="faint">median</span></span>{/if}
  {#if store.mockMode}<span class="warnc">Mock engine</span>{/if}
  <span class="grow"></span>
  <span class="keys faint wide"><span class="kbd">F</span> fit <span class="kbd">G</span> next gap <span class="kbd">Esc</span> clear</span>
</footer>

<style>
  .status {
    display: flex; gap: var(--sp-4); align-items: center; padding: 0 var(--sp-4); min-width: 0; height: 100%;
    border-top: 1px solid var(--border); background: var(--bg-panel); color: var(--text-dim); font-size: var(--fs-sm); white-space: nowrap; overflow: hidden;
  }
  .conn { display: inline-flex; align-items: center; gap: var(--sp-2); }
  .conn.ok { color: var(--truth-ink); }
  .conn.warn { color: var(--warn-ink); }
  .rebuild { display: inline-flex; align-items: center; gap: var(--sp-2); color: var(--accent-ink); }
  .warnc { color: var(--warn-ink); }
  .grow { flex: 1; }
  .keys { display: inline-flex; gap: var(--sp-1); align-items: center; }
  .keys .kbd { margin-left: var(--sp-2); }
  /* A narrow window has no room for both lines: the dot still says the engine is there. */
  @media (max-width: 760px) {
    .wide { display: none; }
    .brief { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  }
</style>
