<script lang="ts">
  // The datasheet in short: the scale statement and the headline numbers; the rest is the Report.
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import { withPass } from '../passes.ts';
  import PlacementLine from '../PlacementLine.svelte';
  import { limitsOf } from '../phone/results.ts';
  import type { Placed } from '../placement.ts';

  let { store }: { store: ProjectStore } = $props();
  const sheet = $derived(store.datasheet);
  const reg = $derived(sheet?.registration as Placed | undefined);
  const mesh = $derived(sheet?.mesh as { triangles?: number; unit?: string } | undefined);
  const limits = $derived(limitsOf(sheet));
  const cloud = $derived(sheet?.points as { count: number; bytes: number } | undefined);
</script>

<Panel title="Datasheet" meta={sheet?.kind === 'full' ? (store.named ? 'earlier full pass' : store.results.pass === 'stale' ? 'full pass, out of date' : 'full pass') : sheet ? 'preview' : ''}>
  {#if sheet}
    {#if store.scale?.statement ?? sheet.scale?.statement}<p class="statement">{store.scale?.statement ?? sheet.scale?.statement}</p>{/if}
    {#if limits.length}
      <ul class="limits" aria-label="What it does not know">{#each limits as l, i (i)}<li>{l}</li>{/each}</ul>
    {/if}
    <dl class="kv">
      {#if reg}<dt>Photographs registered</dt><dd>{reg.registered ?? 0} / {reg.photos ?? 0}</dd>{/if}
      {#if mesh?.triangles}<dt>Mesh triangles</dt><dd>{mesh.triangles.toLocaleString()}</dd>{/if}
      {#if cloud}<dt>Dense points</dt><dd>{cloud.count.toLocaleString()} · {Math.max(1, Math.round(cloud.bytes / 1e6))} MB</dd>{/if}
      {#if mesh?.unit}<dt>Units</dt><dd>{store.factor === null ? 'model units' : 'm'}</dd>{/if}
    </dl>
    <PlacementLine project={store.id} registration={reg} outcome={sheet.outcome} link={!store.named} />
  {:else}
    <p class="note">No datasheet yet: the preview writes one when a run ends. Scale is <span class="mono">{store.scaleState}</span>.</p>
  {/if}
  <p class="note"><a href={withPass(`/projects/${store.id}/report`, store.named)}>The full quality report</a></p>
</Panel>

<style>
  .statement { margin-bottom: var(--sp-3); }
  .limits { margin: 0 0 var(--sp-3); padding-left: var(--sp-4); display: grid; gap: var(--sp-1); color: var(--warn-ink); overflow-wrap: anywhere; }
  .note { margin-top: var(--sp-3); }
</style>
