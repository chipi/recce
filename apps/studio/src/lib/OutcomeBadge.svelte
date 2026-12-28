<script lang="ts">
  import { failedMark, failedSteps, outcomeBadge, type Outcome, type ProductState } from './placement.ts';
  import Icon from './Icon.svelte';
  import ProductIcon from './ProductIcon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  let { outcome, products }: { outcome: Outcome | null | undefined; products?: ProductState[] } = $props();
  const badge = $derived(outcomeBadge(outcome));
  // Beside the badge, which is of the cameras: what became of the products is its own mark.
  const failed = $derived(failedMark(products));
</script>

{#if badge}
  <span class={['outcome', badge.tone]} title={badge.title}><Icon of={Warning} size={12} on />{badge.text}</span>
{/if}
{#if failed}
  <span class="outcome warn"><Icon of={Warning} size={12} on />{#each failedSteps(products) as step (step)}<span class="lost"><ProductIcon name={step} size={12} /></span>{/each}{failed}</span>
{/if}

<style>
  .outcome { display: inline-flex; gap: 3px; align-items: center; justify-self: start; font-family: var(--ui); font-size: 11px; padding: 1px 6px; border-radius: 999px; border: 1px solid; white-space: nowrap; }
  .warn { color: var(--warn-ink); border-color: var(--warn); }
  .lost { display: inline-flex; color: var(--error-ink); }
  .err { color: var(--error-ink); border-color: var(--error); }
</style>
