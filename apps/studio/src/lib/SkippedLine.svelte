<script lang="ts">
  // What an import left where it was: what the project holds, what was deleted from it and what
  // cannot be read; and whether what a browser sent could be checked.
  import { skippedText } from './browse.ts';
  import Icon from './Icon.svelte';
  import CopySimple from 'phosphor-svelte/lib/CopySimpleIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Restore from 'phosphor-svelte/lib/ArrowCounterClockwiseIcon';
  import Question from 'phosphor-svelte/lib/QuestionIcon';
  import FileX from 'phosphor-svelte/lib/FileXIcon';
  import type { NotImported, NotSupported } from './api.ts';

  let {
    already = 0,
    deleted = 0,
    unreadable = 0,
    files = [],
    unverified = 0,
    repaired = 0,
    others = [],
    othersCount = 0,
    onbringback
  }: { already?: number; deleted?: number; unreadable?: number; files?: NotImported[]; unverified?: number; repaired?: number; others?: NotSupported[]; othersCount?: number; onbringback?: () => void } = $props();
  const said = $derived(skippedText({ already, deleted }));
</script>

{#if already || deleted || unreadable || unverified || repaired || othersCount}
  <div class="skipped" role="status">
    {#if said.already}<span><Icon of={CopySimple} />{said.already}</span>{/if}
    {#if said.deleted}<span><Icon of={Trash} />{said.deleted}</span>{/if}
    {#if deleted && onbringback}<button class="btn small" type="button" onclick={onbringback}><Icon of={Restore} />Bring them back</button>{/if}
    {#if repaired}<span><Icon of={Restore} />{repaired} repaired: a damaged or missing original is whole again</span>{/if}
    {#if unverified}<span><Icon of={Question} />{unverified} unverified: not checked by hash; the Studio reads back each copy it stores</span>{/if}
    {#if unreadable}
      <details>
        <summary><Icon of={FileX} />{unreadable} not imported: cannot be read</summary>
        <ul>
          {#each files as f (f.name)}<li><span class="mono">{f.name}</span> {f.reason}</li>{/each}
          {#if unreadable > files.length}<li>and {unreadable - files.length} more</li>{/if}
        </ul>
      </details>
    {/if}
    {#if othersCount}
      <details>
        <summary><Icon of={FileX} />{othersCount} not supported</summary>
        <ul>
          {#each others as f (f.name)}<li><span class="mono">{f.name}</span> {f.why}</li>{/each}
          {#if othersCount > others.length}<li>and {othersCount - others.length} more</li>{/if}
        </ul>
      </details>
    {/if}
  </div>
{/if}

<style>
  .skipped { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-4); font-size: var(--fs-sm); color: var(--text-dim); }
  .skipped > span, summary { display: inline-flex; align-items: center; gap: var(--sp-1); }
  summary { cursor: pointer; color: var(--warn-ink); }
  ul { list-style: none; margin: var(--sp-1) 0 0; padding: 0; overflow-wrap: anywhere; max-height: 14rem; overflow: auto; }
</style>
