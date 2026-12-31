<script lang="ts">
  // A modal question or short form; Escape and a click beside it close it. A `full` one takes the
  // window, and a click beside it does not close it: a drag that turns a model may end there.
  import { onMount, type Snippet } from 'svelte';
  let { title, onclose, children, full = false, wide = false }: { title: string; onclose: () => void; children: Snippet; full?: boolean; wide?: boolean } = $props();
  let box = $state<HTMLDialogElement>();
  onMount(() => box?.showModal());
</script>

<dialog bind:this={box} class={[full && 'full', wide && 'wide']} aria-label={title} oncancel={(e) => (e.preventDefault(), onclose())} onclick={(e) => !full && e.target === box && onclose()}>
  <div class="inside">
    <h2>{title}</h2>
    {@render children()}
  </div>
</dialog>

<style>
  dialog { width: min(480px, calc(100vw - 32px)); max-height: calc(100vh - 32px); padding: 0; background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog.wide { width: min(1000px, calc(100vw - 32px)); }
  dialog::backdrop { background: var(--scrim); }
  dialog.full { width: calc(100vw - 24px); max-width: none; height: calc(100vh - 24px); max-height: none; }
  /* A press on the model leaves the focus on the dialog: no ring around the whole window. */
  dialog.full:focus-visible { outline: none; }
  .full > .inside { display: flex; flex-direction: column; min-height: 100%; height: 100%; box-sizing: border-box; }
  .inside { display: grid; gap: var(--sp-3); padding: var(--sp-4); }
  h2 { font-size: var(--fs-xl); overflow-wrap: anywhere; }
  .inside :global(.btn), .inside :global(.input) { height: 36px; }
  .inside :global(.acts) { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); }
  .inside :global(.input) { width: 100%; min-width: 0; }
</style>
