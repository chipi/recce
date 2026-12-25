<script lang="ts">
  // What became of an import's files: the counts, the names of those lost, and what was left out.
  import type { ImportCounts } from './api.ts';
  import { listed, resultParts } from './importing.ts';
  import Icon from './Icon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import CopySimple from 'phosphor-svelte/lib/CopySimpleIcon';
  import FileX from 'phosphor-svelte/lib/FileXIcon';
  import XCircle from 'phosphor-svelte/lib/XCircleIcon';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  let { counts, message }: { counts: ImportCounts; message?: string } = $props();
  const icons = { stored: CheckCircle, duplicates: CopySimple, unreadable: FileX, failed: XCircle };
  const parts = $derived(resultParts(counts));
  const why = $derived(new Map((counts.not_imported_files ?? []).map((f) => [f.name, f.reason])));
  const lost = $derived(
    [
      { label: 'Unreadable', ...listed(counts.unreadable, counts.unreadable_names) },
      { label: 'Failed', ...listed(counts.failed, counts.failed_names) }
    ].filter((g) => g.names.length)
  );
</script>

<div class="result">
  {#if parts.length}
    <ul class="parts">
      {#each parts as p (p.id)}<li class={p.tone}><Icon of={icons[p.id]} /><b>{p.n}</b> {p.label}</li>{/each}
    </ul>
  {/if}
  {#if lost.length}
    <details>
      <summary>Show names</summary>
      {#each lost as g (g.label)}
        <p class="note">{g.label}</p>
        <ul class="names mono">
          {#each g.names as n, i (i)}<li>{n}{#if why.has(n)}<span class="why faint">{why.get(n)}</span>{/if}</li>{/each}
          {#if g.more}<li class="faint">and {g.more} more</li>{/if}
        </ul>
      {/each}
    </details>
  {/if}
  {#if counts.broken_off}<p class="warnline"><Icon of={Warning} />{counts.broken_off}</p>{/if}
  {#if counts.kept_in}<p class="note kept">The files that failed are kept in <span class="mono">{counts.kept_in}</span></p>{/if}
  {#if counts.not_imported}
    <p class="warnline"><Icon of={Warning} />{message ?? `${counts.not_imported} more were not imported: one import holds only so many. Import their folders one by one.`}</p>
  {/if}
  {#if counts.unreadable_folders}
    <p class="warnline"><Icon of={Warning} />{counts.unreadable_folders} {counts.unreadable_folders === 1 ? 'folder' : 'folders'} could not be read.</p>
  {/if}
</div>

<style>
  .result { display: grid; gap: var(--sp-2); min-width: 0; }
  .result:empty { display: none; }
  ul { list-style: none; margin: 0; padding: 0; }
  .parts { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-4); font-size: var(--fs-sm); }
  .parts li { display: inline-flex; align-items: center; gap: var(--sp-1); white-space: nowrap; }
  .parts b { font-family: var(--mono); font-weight: 500; }
  .ok { color: var(--truth-ink); }
  .dim { color: var(--text-dim); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
  summary { cursor: pointer; color: var(--accent-ink); width: fit-content; font-size: var(--fs-sm); }
  .names { overflow-wrap: anywhere; margin-bottom: var(--sp-2); }
  .why { margin-left: var(--sp-3); }
  .kept { overflow-wrap: anywhere; }
  .warnline { display: flex; align-items: flex-start; gap: var(--sp-2); color: var(--warn-ink); font-size: var(--fs-sm); line-height: 1.45; }
</style>
