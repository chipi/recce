<script lang="ts">
  // The datasheet in short: the scale statement and the headline numbers; the rest is the Report.
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import PlacementLine from '../PlacementLine.svelte';
  import type { Placed } from '../placement.ts';

  let { store }: { store: ProjectStore } = $props();
  const sheet = $derived(store.datasheet);
  const reg = $derived(sheet?.registration as Placed | undefined);
  const mesh = $derived(sheet?.mesh as { triangles?: number; unit?: string } | undefined);
  const cloud = $derived(sheet?.points as { count: number; bytes: number } | undefined);
</script>

<Panel title="Datasheet" meta={sheet?.kind === 'full' ? (store.results.pass === 'stale' ? 'full pass, out of date' : 'full pass') : sheet ? 'preview' : ''}>
  {#if sheet}
    {#if store.scale?.statement ?? sheet.scale?.statement}<p class="statement">{store.scale?.statement ?? sheet.scale?.statement}</p>{/if}
    <dl class="kv">
      {#if reg}<dt>Photographs registered</dt><dd>{reg.registered ?? 0} / {reg.photos ?? 0}</dd>{/if}
      {#if mesh?.triangles}<dt>Mesh triangles</dt><dd>{mesh.triangles.toLocaleString()}</dd>{/if}
      {#if cloud}<dt>Dense points</dt><dd>{cloud.count.toLocaleString()} · {Math.max(1, Math.round(cloud.bytes / 1e6))} MB</dd>{/if}
      {#if mesh?.unit}<dt>Units</dt><dd>{store.factor === null ? 'model units' : 'm'}</dd>{/if}
    </dl>
    <PlacementLine project={store.id} registration={reg} />
  {:else}
    <p class="note">No datasheet yet: the preview writes one when a run ends. Scale is <span class="mono">{store.scaleState}</span>.</p>
  {/if}
  <p class="note"><a href={`/projects/${store.id}/report`}>The full quality report</a></p>
</Panel>

<style>
  .statement { margin-bottom: var(--sp-3); }
  .note { margin-top: var(--sp-3); }
</style>
