<script lang="ts">
  import { outcomeBadge, type Outcome } from './placement.ts';
  import Icon from './Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  let { outcome }: { outcome: Outcome | null | undefined } = $props();
  const badge = $derived(outcomeBadge(outcome));
</script>

{#if badge}
  <span class={['outcome', badge.tone]} title={badge.title}><Icon of={Warning} size={12} on />{badge.text}</span>
{/if}

<style>
  .outcome { display: inline-flex; gap: 3px; align-items: center; justify-self: start; font-family: var(--ui); font-size: 11px; padding: 1px 6px; border-radius: 999px; border: 1px solid; white-space: nowrap; }
  .warn { color: var(--warn-ink); border-color: var(--warn); }
  .err { color: var(--error-ink); border-color: var(--error); }
</style>
