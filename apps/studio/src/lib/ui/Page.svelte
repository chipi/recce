<script lang="ts">
  // A document page in the frame (library, report, jobs, shares, import, settings): a heading
  // with its one-line purpose, actions at the right, then the content at a reading width.
  import type { Snippet } from 'svelte';
  let { title, lede, context, actions, children, wide = false, full = false }: { title: string; lede?: string; context?: Snippet; actions?: Snippet; children: Snippet; wide?: boolean; full?: boolean } = $props();
</script>

<div class={['page', wide && 'wide', full && 'full']}>
  <header>
    <div class="titles">
      {@render context?.()}
      <h1>{title}</h1>
      {#if lede}<p class="note">{lede}</p>{/if}
    </div>
    {#if actions}<div class="acts">{@render actions()}</div>{/if}
  </header>
  {@render children()}
</div>

<style>
  .page { max-width: 960px; margin: 0 auto; padding: var(--sp-8) var(--sp-4); display: grid; gap: var(--sp-6); align-content: start; }
  .page.wide { max-width: 1120px; }
  .page.full { max-width: 1600px; }
  header { display: flex; justify-content: space-between; align-items: flex-end; gap: var(--sp-4); flex-wrap: wrap; }
  .titles { display: grid; gap: var(--sp-2); min-width: 0; }
  h1 { font-size: var(--fs-2xl); }
  .titles .note { max-width: 70ch; font-size: var(--fs-md); }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
  @media (max-width: 600px) { .page { padding: var(--sp-6) var(--sp-4); } }
</style>
