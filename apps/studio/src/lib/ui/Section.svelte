<script lang="ts">
  // A part of a panel that opens and closes; several can be open. Closed, it says its state.
  import type { Component, Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  import CaretDown from 'phosphor-svelte/lib/CaretDownIcon';
  import CaretRight from 'phosphor-svelte/lib/CaretRightIcon';

  let {
    title,
    icon,
    color,
    summary = '',
    open,
    reason = '',
    ontoggle,
    children
  }: { title: string; icon: Component; color: string; summary?: string; open: boolean; reason?: string; ontoggle: () => void; children: Snippet } = $props();
  const id = $props.id();
  const expanded = $derived(open && !reason);
</script>

<section class={['section', reason && 'off']} style:--section={color}>
  <h2>
    <button type="button" aria-expanded={expanded} aria-controls={id} aria-describedby={reason ? `${id}-why` : undefined} disabled={!!reason} onclick={ontoggle}>
      <span class="glyph"><Icon of={icon} size={18} on={expanded} /></span>
      <span class="title">{title}</span>
      <span class="summary">{expanded || reason ? '' : summary}</span>
      <Icon of={expanded ? CaretDown : CaretRight} size={14} />
    </button>
  </h2>
  {#if reason}<p class="note why" id="{id}-why">{reason}</p>{/if}
  <div class="body" {id} hidden={!expanded}>
    {#if expanded}{@render children()}{/if}
  </div>
</section>

<style>
  .section { border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-panel); min-width: 0; }
  h2 { font-size: var(--fs-md); }
  button { display: flex; align-items: center; gap: var(--sp-2); width: 100%; min-height: 36px; padding: var(--sp-1) var(--sp-2); border: 0; border-radius: var(--r-3); background: none; text-align: left; cursor: pointer; font-weight: 600; }
  button:hover:not(:disabled) { background: var(--bg-hover); }
  button:disabled { cursor: default; color: var(--text-dim); }
  .glyph { display: inline-flex; flex: none; color: var(--section); }
  .off .glyph { opacity: .5; }
  .title { flex: none; }
  .summary { flex: 1; min-width: 0; text-align: right; font-weight: 400; font-size: var(--fs-sm); color: var(--text-dim); overflow-wrap: anywhere; }
  .why { padding: 0 var(--sp-2) var(--sp-2); }
  .body { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-2); padding: var(--sp-1) var(--sp-2) var(--sp-2); }
</style>
