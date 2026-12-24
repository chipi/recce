<script lang="ts">
  // What arrived whole, in one line: an icon, a colour, a number and its word.
  import type { Component } from 'svelte';
  import { inventoryParts, type InventoryCounts, type InventoryPart } from './inventory.ts';
  import Icon from './Icon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import Question from 'phosphor-svelte/lib/QuestionIcon';
  import MinusCircle from 'phosphor-svelte/lib/MinusCircleIcon';
  import XCircle from 'phosphor-svelte/lib/XCircleIcon';
  import FileDashed from 'phosphor-svelte/lib/FileDashedIcon';
  import WarningOctagon from 'phosphor-svelte/lib/WarningOctagonIcon';
  import ArrowDown from 'phosphor-svelte/lib/ArrowLineDownIcon';

  let { counts }: { counts: InventoryCounts } = $props();
  const ICONS: Partial<Record<InventoryPart['id'], Component>> = {
    verified: CheckCircle, unverified: Question, omitted: MinusCircle, rejected: XCircle, missing: FileDashed, mismatch: WarningOctagon, dropped: ArrowDown
  };
  const parts = $derived(inventoryParts(counts));
</script>

{#if parts.length}
  <ul class="inv" aria-label="Files">
    {#each parts as p (p.id)}<li class={p.tone}><Icon of={ICONS[p.id]!} size={14} /><b>{p.n.toLocaleString('en-US')}</b> {p.label}</li>{/each}
  </ul>
{/if}

<style>
  .inv { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-3); list-style: none; margin: 0; padding: 0; font-size: var(--fs-sm); }
  li { display: inline-flex; align-items: center; gap: var(--sp-1); white-space: nowrap; }
  b { font-family: var(--mono); font-weight: 500; }
  .ok { color: var(--truth-ink); }
  .dim { color: var(--text-dim); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
</style>
