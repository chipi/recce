<script lang="ts">
  // A modal question or short form; Escape and a click beside it close it.
  import { onMount, type Snippet } from 'svelte';
  let { title, onclose, children }: { title: string; onclose: () => void; children: Snippet } = $props();
  let box = $state<HTMLDialogElement>();
  onMount(() => box?.showModal());
</script>

<dialog bind:this={box} aria-label={title} oncancel={(e) => (e.preventDefault(), onclose())} onclick={(e) => e.target === box && onclose()}>
  <div class="inside">
    <h2>{title}</h2>
    {@render children()}
  </div>
</dialog>

<style>
  dialog { width: min(480px, calc(100vw - 32px)); max-height: calc(100vh - 32px); padding: 0; background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog::backdrop { background: var(--scrim); }
  .inside { display: grid; gap: var(--sp-3); padding: var(--sp-4); }
  h2 { font-size: var(--fs-xl); overflow-wrap: anywhere; }
  .inside :global(.btn), .inside :global(.input) { height: 36px; }
  .inside :global(.acts) { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); }
  .inside :global(.input) { width: 100%; min-width: 0; }
</style>
