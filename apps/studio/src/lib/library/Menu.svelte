<script lang="ts">
  // A button that opens a small panel under it; a click elsewhere or Escape closes it.
  import type { Snippet } from 'svelte';
  let {
    label,
    button,
    children,
    align = 'left',
    up = false,
    cls = 'btn',
    onopen
  }: { label: string; button: Snippet; children: Snippet<[() => void]>; align?: 'left' | 'right'; up?: boolean; cls?: string; onopen?: () => void } = $props();
  let open = $state(false);
  let root = $state<HTMLElement>();
  let trigger = $state<HTMLButtonElement>();
  const close = () => (open = false);
  function flip() {
    open = !open;
    if (open) onopen?.();
  }
</script>

<svelte:window onpointerdown={(e) => open && !root?.contains(e.target as Node) && close()} />

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="menu" bind:this={root} onkeydown={(e) => { if (open && e.key === 'Escape') { e.stopPropagation(); close(); trigger?.focus(); } }}>
  <button type="button" bind:this={trigger} class={cls} aria-haspopup="true" aria-expanded={open} aria-label={label} title={label} onclick={flip}>{@render button()}</button>
  {#if open}<div class={['drop', align, up && 'up']} data-keys="own">{@render children(close)}</div>{/if}
</div>

<style>
  .menu { position: relative; min-width: 0; flex: none; }
  .drop { position: absolute; top: calc(100% + 4px); z-index: 30; min-width: 220px; width: max-content; max-width: min(420px, calc(100vw - 24px)); max-height: 60vh; overflow: auto; padding: var(--sp-1); background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  .drop.left { left: 0; }
  .drop.right { right: 0; }
  .drop.up { top: auto; bottom: calc(100% + 4px); }
  .drop :global(.item) { display: flex; align-items: center; gap: var(--sp-2); width: 100%; min-height: 36px; padding: 0 var(--sp-3); border: 0; border-radius: var(--r-2); background: transparent; color: var(--text); cursor: pointer; text-align: left; white-space: nowrap; }
  .drop :global(.item:hover:not(:disabled)) { background: var(--bg-hover); }
  .drop :global(.item:disabled) { opacity: .5; cursor: default; }
  .drop :global(.item.danger) { color: var(--error-ink); }
</style>
