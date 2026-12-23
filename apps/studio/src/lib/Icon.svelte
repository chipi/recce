<script lang="ts">
  // Phosphor at the light weight everywhere; the fill weight marks a selected or active state (owner, 2026-12-23).
  import type { Component } from 'svelte';
  let { of, size = 16, on = false }: { of: Component<{ size?: number | string; weight?: 'light' | 'fill' }>; size?: number; on?: boolean } = $props();
  const Of = $derived(of);
</script>

<span class="ic" aria-hidden="true"><Of {size} weight={on ? 'fill' : 'light'} /></span>

<style>
  .ic { display: inline-flex; flex: none; line-height: 0; }
</style>
