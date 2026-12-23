<script lang="ts">
  // A panel section (RC-M1): an uppercase title, an optional mono meta at the right, a 16 px frame.
  import type { Snippet } from 'svelte';
  let { title, meta, actions, children }: { title: string; meta?: string; actions?: Snippet; children: Snippet } = $props();
</script>

<section class="sec">
  <h2>
    <span>{title}</span>
    {#if meta || actions}<span class="end">{#if meta}<span class="meta">{meta}</span>{/if}{@render actions?.()}</span>{/if}
  </h2>
  {@render children()}
</section>

<style>
  .end { display: inline-flex; align-items: center; gap: var(--sp-2); }
</style>
