<script lang="ts">
  import { placementLine, type Placed } from './placement.ts';
  import Icon from './Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  let { project, registration }: { project: string; registration: Placed | undefined } = $props();
  const line = $derived(placementLine(registration));
</script>

{#if line}
  <p class={['placed', line.tone]}>
    <Icon of={Warning} on />
    <a href={`/projects/${project}/library?show=unplaced`} title="Show the photographs that were not placed">{line.text}</a>
  </p>
{/if}

<style>
  .placed { display: flex; gap: var(--sp-2); align-items: baseline; font-family: var(--ui); font-size: var(--fs-md); overflow-wrap: anywhere; }
  .placed a { color: inherit; text-decoration: underline; min-width: 0; }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
</style>
