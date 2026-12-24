<script lang="ts">
  // A modal over the page: a confirmation, a panel, or with `sheet` one that rises from the bottom.
  // The browser's own dialog keeps the focus inside and closes on Escape.
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  import X from 'phosphor-svelte/lib/XIcon';
  let { title, onclose, children, sheet = false }: { title: string; onclose: () => void; children: Snippet; sheet?: boolean } = $props();
  const open = (node: HTMLDialogElement) => {
    node.showModal();
    return () => node.close();
  };
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog class={[sheet && 'sheet']} aria-label={title} {@attach open} oncancel={(e) => (e.preventDefault(), onclose())} onclick={(e) => e.target === e.currentTarget && onclose()}>
  <div class="inner">
    <header><h2>{title}</h2><button type="button" class="iconbtn" aria-label="Close" onclick={onclose}><Icon of={X} /></button></header>
    {@render children()}
  </div>
</dialog>

<style>
  dialog { padding: 0; border: 1px solid var(--border-strong); border-radius: var(--r-3); background: var(--bg-panel); color: var(--text); box-shadow: var(--shadow-pop); width: min(460px, calc(100vw - 32px)); max-height: calc(100dvh - 64px); }
  dialog::backdrop { background: var(--scrim); }
  dialog.sheet { margin: auto 0 0; width: 100%; max-width: 100%; max-height: 85dvh; border-radius: var(--r-3) var(--r-3) 0 0; border-width: 1px 0 0; }
  .inner { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); padding: var(--sp-4); }
  header { display: flex; justify-content: space-between; align-items: center; gap: var(--sp-3); }
  h2 { font-size: var(--fs-xl); }
</style>
