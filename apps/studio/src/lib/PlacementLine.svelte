<script lang="ts">
  import { placementLine, type Outcome, type Placed } from './placement.ts';
  import Icon from './Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  // `link`: the Library speaks of the newest pass, so an earlier one's line leads nowhere.
  let { project, registration, outcome, link = true }: { project: string; registration: Placed | undefined; outcome?: Outcome | null; link?: boolean } = $props();
  const line = $derived(placementLine(registration, outcome));
</script>

{#if line}
  <p class={['placed', line.tone]}>
    <Icon of={Warning} on />
    {#if link}
      <a href={`/projects/${project}/library?show=unplaced`} title="Show the photographs that were not placed">{line.text}</a>
    {:else}
      <span>{line.text}</span>
    {/if}
  </p>
{/if}

<style>
  .placed { display: flex; gap: var(--sp-2); align-items: baseline; font-family: var(--ui); font-size: var(--fs-md); overflow-wrap: anywhere; }
  .placed a { color: inherit; text-decoration: underline; min-width: 0; }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
</style>
