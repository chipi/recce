<script lang="ts">
  // The outliner (RC-M1): layers to show or hide, runs, counts, latencies, what has no place.
  import type { RunRow } from '../api.ts';
  import type { Layers } from '../scene.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import { heldKey, runVar } from '../model.ts';
  import Panel from '../ui/Panel.svelte';
  import Icon from '../Icon.svelte';
  import Eye from 'phosphor-svelte/lib/EyeIcon';
  import EyeSlash from 'phosphor-svelte/lib/EyeSlashIcon';

  let {
    store,
    layers = $bindable(),
    fullMesh,
    catalogRuns = []
  }: { store: ProjectStore; layers: Layers; fullMesh: boolean; catalogRuns?: RunRow[] } = $props();
  // Every run the catalog holds, with what the preview made of it; a run the preview never saw
  // (an import it could not place) still shows, with its stored count.
  const runRows = $derived.by(() => {
    const seen = new Map(store.perRun.map((r, i) => [r.id, { ...r, i }]));
    const ids = [...new Set([...catalogRuns.map((r) => r.run_id), ...store.perRun.map((r) => r.id)])];
    return ids.map((id) => {
      const live = seen.get(id);
      const row = catalogRuns.find((r) => r.run_id === id);
      return {
        id,
        i: live?.i ?? store.s.runs.length,
        // The catalog count is read once; during a capture the preview runs ahead of it.
        stored: Math.max(row?.photos ?? 0, live?.placed ?? 0),
        placed: live?.placed ?? 0,
        confirmed: live?.confirmed ?? 0,
        imported: row?.device === 'import'
      };
    });
  });
  const s = $derived(store.s);
  const ms = (x: number) => String(Math.round(x));
  const rows = $derived.by(() => {
    // The points buffer is not reactive; its tick is.
    void store.pointsTick;
    const points = store.drawnPoints.xyz.length / 3;
    const surface = { key: 'surface' as const, label: fullMesh ? 'Full pass mesh' : "Surface from the phone's depth", swatch: 'var(--sw-surface)', count: s.surface && !fullMesh ? `v${s.surface.version}` : '' };
    return [
    // Without a phone's depth the preview draws no surface: there is no layer to show.
    ...(fullMesh || !store.cameraOnly ? [surface] : []),
    { key: 'cameras' as const, label: 'Photographs', swatch: runVar(0), count: String(store.drawnPlaced) },
    { key: 'gaps' as const, label: 'Gap pins', swatch: 'var(--new)', count: String(store.gapView.gaps.length) },
    { key: 'points' as const, label: 'Matched points', swatch: 'var(--sw-points)', count: points.toLocaleString() }
    ];
  });
</script>

<Panel title="Layers">
  {#each rows as r (r.key)}
    <button class={['row', !layers[r.key] && 'off']} onclick={() => (layers = { ...layers, [r.key]: !layers[r.key] })} aria-pressed={layers[r.key]}>
      <span class="sw" style:background={r.swatch}></span><span class="label">{r.label}</span>
      {#if r.count}<span class="sub end">{r.count}</span>{/if}
      <span class={['eye', !r.count && 'push']}><Icon of={layers[r.key] ? Eye : EyeSlash} /></span>
    </button>
  {/each}
  {#if store.gapView.hidden}<p class="note">Gaps are shown in the preview only</p>{/if}
</Panel>

<Panel title="Runs" meta={String(runRows.length)}>
  {#each runRows as r (r.id)}
    <div class="row static" title="{r.stored} stored, {r.placed} placed, {r.confirmed} confirmed by the images{r.imported ? '; imported' : ''}">
      <span class="sw round" style:background={runVar(r.i)}></span>
      <span class="mono">{r.id}</span>
      <span class="sub end">{r.placed} / {r.stored} placed{r.confirmed ? ` · ${r.confirmed} confirmed` : ''}</span>
    </div>
  {:else}
    <p class="note">No run yet. A run starts when the phone sends its first photograph, or with an import.</p>
  {/each}
</Panel>

<Panel title="Photographs">
  <dl class="kv">
    <dt>Received</dt><dd>{s.received}</dd>
    {#if !store.cameraOnly}<dt>Placed by the phone</dt><dd>{store.byDevice}</dd>{/if}
    <dt>Confirmed by the images</dt><dd>{store.confirmed.length}</dd>
    <dt>Reprojection error, median</dt><dd>{#if store.reprojection === null}<span class="unit">none yet</span>{:else}{store.reprojection.toFixed(1)} <span class="unit">px</span>{/if}</dd>
    {#if s.unaligned}<dt>In a frame of their own</dt><dd>{s.unaligned} <span class="unit">not drawn: no phone pose</span></dd>{/if}
    <dt>Surface</dt><dd>{#if s.surface}{s.surface.views} <span class="unit">views</span>{:else}<span class="unit">none yet</span>{/if}</dd>
    {#if s.surface?.triangles}<dt>Triangles</dt><dd>{s.surface.triangles.toLocaleString()}</dd>{/if}
  </dl>
</Panel>

<Panel title="Per photograph" meta="median · p95">
  <dl class="kv">
    <dt>Received to placed</dt>
    <dd>{#if store.latPlaced}{ms(store.latPlaced.median)} · {ms(store.latPlaced.p95)} <span class="unit">ms</span>{:else}<span class="unit">no data</span>{/if}</dd>
    <dt>Received to gaps</dt>
    <dd>{#if store.latGaps}{ms(store.latGaps.median)} · {ms(store.latGaps.p95)} <span class="unit">ms</span>{:else}<span class="unit">no data</span>{/if}</dd>
  </dl>
  {#if store.mockMode}<p class="note">Mock mode: VGA frames understate HEIC cost; these are not the engine's numbers.</p>{/if}
</Panel>

{#if store.unplacedHeld.length}
  <Panel title="Not placed" meta={String(store.unplacedHeld.length)}>
    <ul class="held">
      {#each store.unplacedHeld as h (heldKey(h))}
        <li><span class="mono">{h.run_id ? `${h.run_id} · ` : ''}{h.photo_id}</span><span class="faint" title={h.detail}>{h.reason.replaceAll('_', ' ')}</span></li>
      {/each}
    </ul>
  </Panel>
{/if}

<style>
  .row {
    display: flex; align-items: center; gap: var(--sp-2); width: calc(100% + var(--sp-4)); height: 28px; padding: 0 var(--sp-2);
    margin: 0 calc(var(--sp-2) * -1); border: 0; background: transparent; border-radius: var(--r-2); cursor: pointer;
    text-align: left; white-space: nowrap; transition: background var(--dur-fast);
  }
  .row:hover { background: var(--bg-hover); }
  .row.static { cursor: default; }
  .row.static:hover { background: transparent; }
  .row.off { color: var(--text-faint); }
  .label { overflow: hidden; text-overflow: ellipsis; }
  .sw { width: 10px; height: 10px; border-radius: var(--r-1); flex: none; }
  .sw.round { border-radius: 50%; }
  .sub { color: var(--text-faint); font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; }
  .sub.end { margin-left: auto; font-family: var(--mono); }
  .eye { margin-left: var(--sp-2); display: inline-flex; color: var(--text-dim); }
  .eye.push { margin-left: auto; }
  .row.off .eye { opacity: .5; }
  .held { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .held li { display: grid; gap: 2px; }
</style>
