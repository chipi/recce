<script lang="ts">
  // Where a browser of the Studio's computer is: up one folder, and each step back.
  import Icon from './Icon.svelte';
  import ArrowUp from 'phosphor-svelte/lib/ArrowUpIcon';

  let { trail, rel, ongo }: { trail: { label: string; rel: string }[]; rel: string; ongo: (rel: string) => void } = $props();
</script>

<div class="trail">
  <button type="button" class="iconbtn" disabled={!rel} onclick={() => ongo(rel.split('/').slice(0, -1).join('/'))} aria-label="Up one folder" title="Up one folder"><Icon of={ArrowUp} /></button>
  <ol>
    {#each trail as c, i (c.rel)}
      <li>
        {#if i === trail.length - 1}<b>{c.label}</b>{:else}<button type="button" class="step" onclick={() => ongo(c.rel)}>{c.label}</button>{/if}
      </li>
    {/each}
  </ol>
</div>

<style>
  .trail { display: flex; align-items: center; gap: var(--sp-3); min-width: 0; }
  .iconbtn:disabled { opacity: .5; cursor: default; }
  ol { display: flex; flex-wrap: wrap; gap: var(--sp-1); min-width: 0; overflow-wrap: anywhere; list-style: none; margin: 0; padding: 0; }
  li + li::before { content: '/'; color: var(--text-faint); margin-right: var(--sp-1); }
  .step { border: 0; background: none; padding: 0; color: var(--accent-ink); cursor: pointer; }
</style>
