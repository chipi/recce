<script lang="ts">
  // The outliner (RC-M1): layers to show or hide, runs, counts, latencies, what has no place.
  import { api, type RunRow } from '../api.ts';
  import { placing, type CheckPoints } from '../checkPoints.ts';
  import { END_ASK, RUNS_EVERY_MS, mayEnd, openBesides, watchRuns } from '../openRuns.ts';
  import type { Layers } from '../scene.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import { gridShown, heldKey, runVar } from '../model.ts';
  import { runsNote } from '../importing.ts';
  import { shortCount } from '../stats.ts';
  import type { Source } from '../results.ts';
  import { withPass } from '../passes.ts';
  import Panel from '../ui/Panel.svelte';
  import Segmented from '../ui/Segmented.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import Icon from '../Icon.svelte';
  import ProductIcon from '../ProductIcon.svelte';
  import Eye from 'phosphor-svelte/lib/EyeIcon';
  import EyeSlash from 'phosphor-svelte/lib/EyeSlashIcon';

  let {
    store,
    layers = $bindable(),
    fullMesh,
    catalogRuns = [],
    onruns,
    pass = null,
    checks = null
  }: {
    store: ProjectStore;
    layers: Layers;
    fullMesh: boolean;
    catalogRuns?: RunRow[];
    /** Reads the runs again; without it none can be ended (an earlier pass is only read). */
    onruns?: () => Promise<unknown>;
    pass?: string | null;
    /** What the given check points say, as the report does; null: not read. */
    checks?: CheckPoints | null;
  } = $props();
  const checkLine = $derived(placing(checks) ? checks!.placement!.line : (checks?.limit ?? null));
  const checkCount = $derived(checks?.result?.points.filter((p) => p.at).length ?? 0);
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
  const res = $derived(store.results);
  const full = $derived(res.source === 'pass');
  // A pass lists the runs it was made of: a capture still open is listed with them, to be ended.
  const shownRuns = $derived(
    full
      ? [
          ...res.runs.map((r) => ({ id: r.id, i: Math.max(0, store.s.runs.indexOf(r.id)), stored: r.of ?? 0, placed: r.placed, confirmed: 0, imported: false, outside: false })),
          ...openBesides(onruns ? catalogRuns : [], res.runs.map((r) => r.id)).map((r) => ({ id: r.run_id, i: store.s.runs.length, stored: r.photos, placed: 0, confirmed: 0, imported: false, outside: true }))
        ]
      : runRows.map((r) => ({ ...r, outside: false }))
  );
  const s = $derived(store.s);
  const watching = $derived(!!onruns && watchRuns(catalogRuns, store.s.runs));
  $effect(() => {
    if (!watching) return;
    const t = setInterval(() => void onruns?.(), RUNS_EVERY_MS);
    return () => clearInterval(t);
  });
  let asking = $state('');
  let ending = $state('');
  let endError = $state('');
  async function end(runId: string) {
    asking = '';
    endError = '';
    ending = runId;
    try {
      await api.endRun(store.id, runId);
    } catch (e) {
      endError = `The run was not ended: ${(e as Error).message}`;
    }
    await onruns?.();
    ending = '';
  }
  const split = $derived(runsNote(catalogRuns));
  function taken(id: string) {
    const c = catalogRuns.find((r) => r.run_id === id)?.captured;
    return c ? `; taken ${c.from.replace('T', ' ').slice(0, 16)} to ${c.to.replace('T', ' ').slice(0, 16)}` : '';
  }
  const ms = (x: number) => String(Math.round(x));
  const gridOn = $derived(gridShown(layers.grid, store.floorKnown, store.overSplat));
  // Unset, the check points are shown where there are any.
  const isOn = (key: keyof Layers) => (key === 'grid' ? gridOn : key === 'checks' ? layers.checks !== false : !!layers[key]);
  const rows = $derived.by(() => {
    // The points buffer is not reactive; its tick is.
    void store.pointsTick;
    const points = store.drawnPoints.xyz.length / 3;
    const surface = { key: 'surface' as const, label: fullMesh ? 'Full pass mesh' : "Surface from the phone's depth", swatch: 'var(--sw-surface)', count: s.surface && !fullMesh ? `v${s.surface.version}` : '' };
    return [
    // Without a phone's depth the preview draws no surface: there is no layer to show.
    ...(fullMesh || !store.cameraOnly ? [surface] : []),
    { key: 'cameras' as const, label: 'Photographs', swatch: runVar(0), count: String(store.drawnPlaced) },
    ...(store.previewAdvises ? [{ key: 'gaps' as const, label: 'Gap pins', swatch: 'var(--new)', count: String(store.gapView.gaps.length) }] : []),
    { key: 'points' as const, label: 'Matched points', swatch: 'var(--sw-points)', count: points.toLocaleString() },
    ...(checkCount ? [{ key: 'checks' as const, label: placing(checks) ? 'Survey points' : 'Check points', swatch: 'var(--plan-stand)', count: String(checkCount) }] : []),
    { key: 'grid' as const, label: 'Floor grid', swatch: 'var(--grid-major)', count: '' }
    ];
  });
</script>

<Panel title="Layers" meta={store.pass ? (store.ownPass ? 'Full pass' : 'Preview') : ''}>
  {#each rows as r (r.key)}
    <button class={['row', !isOn(r.key) && 'off']} onclick={() => (layers = { ...layers, [r.key]: !isOn(r.key) })} aria-pressed={isOn(r.key)}>
      <span class="sw" style:background={r.swatch}></span>{#if r.key === 'surface' && fullMesh}<ProductIcon name="mesh" size={14} on={isOn(r.key)} />{/if}<span class="label">{r.label}</span>
      {#if r.count}<span class="sub end">{r.count}</span>{/if}
      <span class={['eye', !r.count && 'push']}><Icon of={isOn(r.key) ? Eye : EyeSlash} /></span>
    </button>
  {/each}
  {#if store.gapView.hidden && store.previewAdvises}<p class="note">Gaps are shown in the preview only</p>{/if}
</Panel>

{#if res.pass !== 'none'}
  <Panel title="Numbers from">
    {#if store.named && full}
      <p class="note source">{store.sourceLabel}</p>
    {:else if store.noPreview && full}
      <p class="note source">{store.sourceLabel}. This project has no live preview.</p>
      {#if res.note}<p class="note">{res.note}</p>{/if}
    {:else if res.pass === 'current'}
      <Segmented
        label="Numbers from"
        options={[{ id: 'pass', label: 'Full pass' }, { id: 'preview', label: 'Preview' }]}
        value={res.source}
        onchange={(id) => (store.chosenSource = id as Source)}
      />
      <p class="note source">{store.sourceLabel}</p>
    {:else}
      <p class="source"><span class="chip small warn"><Icon of={Warning} on />Preview</span></p>
      <p class="note">{res.note}</p>
    {/if}
  </Panel>
{/if}

<Panel title="Runs" meta={String(shownRuns.length)}>
  {#each shownRuns as r (r.id)}
    <div class="row static" title={r.outside ? `${r.stored} stored; not in the full pass` : full ? `${r.stored} given to the full pass, ${r.placed} placed` : `${r.stored} stored, ${r.placed} placed, ${r.confirmed} confirmed by the images${r.imported ? '; imported' : ''}${taken(r.id)}`}>
      <span class="sw round" style:background={runVar(r.i)}></span>
      <span class="mono">{r.id}</span>
      <span class="sub end">{#if r.outside}<span>{r.stored} stored, not in this pass</span>{:else}<span>{r.placed} / {r.stored} placed</span>{#if r.confirmed}<span>&nbsp;· {r.confirmed} confirmed</span>{/if}{/if}</span>
    </div>
    {#if onruns && mayEnd(catalogRuns.find((c) => c.run_id === r.id))}
      {#if asking === r.id}
        <p class="note">{END_ASK}</p>
        <div class="acts">
          <button class="btn small" onclick={() => (asking = '')}>Keep it open</button>
          <button class="btn small" onclick={(e) => e.detail < 2 && end(r.id)}>End the run</button>
        </div>
      {:else}
        <div class="acts"><button class="btn small" onclick={() => (asking = r.id)} disabled={ending !== ''}>{ending === r.id ? 'Ending' : 'End run…'}</button></div>
      {/if}
    {/if}
  {:else}
    <p class="note">No run yet. A run starts when the phone sends its first photograph, or with an import.</p>
  {/each}
  {#if split}<p class="note">{split}</p>{/if}
  {#if endError}<p class="note err">{endError}</p>{/if}
</Panel>

<Panel title="Photographs" meta={full ? 'Full pass' : 'Preview'}>
  <dl class="kv">
    <dt>Received</dt><dd class="num">{res.received}</dd>
    {#if full}
      <dt>Placed</dt><dd class="num">{res.placed}</dd>
      {#if res.received > res.placed + res.unplaced.length}<dt>Not in the pass</dt><dd class="num">{res.received - res.placed - res.unplaced.length}</dd>{/if}
      <dt>Reprojection error, mean{#if store.passReprojection !== null && store.passPictureSide}<span class="unit in"> in {store.passPictureSide} px pictures</span>{/if}</dt><dd class="num">{#if store.passReprojection === null}<span class="unit">not stated</span>{:else}{store.passReprojection.toFixed(1)} <span class="unit">px</span>{/if}</dd>
      {#if store.passTriangles}<dt><span class="of"><ProductIcon name="mesh" size={14} /></span>Mesh triangles</dt><dd class="num" title={store.passTriangles.toLocaleString()}>{shortCount(store.passTriangles)}</dd>{/if}
    {:else}
      {#if !store.cameraOnly}<dt>Placed by the phone</dt><dd class="num">{res.byDevice}</dd>{/if}
      <dt>Confirmed by the images</dt><dd class="num">{res.confirmed}</dd>
      <dt>Reprojection error, median{#if res.reprojection !== null && store.previewPictureSide}<span class="unit in"> in pictures up to {store.previewPictureSide} px</span>{/if}</dt><dd class="num">{#if res.reprojection === null}<span class="unit">none yet</span>{:else}{res.reprojection.toFixed(1)} <span class="unit">px</span>{/if}</dd>
      {#if s.unaligned}<dt>In a frame of their own</dt><dd>{s.unaligned} <span class="unit">not drawn: no phone pose</span></dd>{/if}
      <dt>Surface</dt><dd class="num">{#if s.surface}{s.surface.views} <span class="unit">views</span>{:else}<span class="unit">none yet</span>{/if}</dd>
      {#if s.surface?.triangles}<dt>Triangles</dt><dd class="num" title={s.surface.triangles.toLocaleString()}>{shortCount(s.surface.triangles)}</dd>{/if}
    {/if}
  </dl>
  {#if checkLine}
    <p class="note">{checkLine} <a href={withPass(`/projects/${store.id}/report#check-points`, pass)}>{placing(checks) ? 'Survey points' : 'Check points'} in the report</a></p>
  {:else if (full ? store.passReprojection : res.reprojection) !== null && !store.scale?.references && !store.scale?.bars?.given && store.scaleState !== 'scaled-by-markers' && store.scaleState !== 'from-markers'}
    <p class="note">No accuracy check: no reference or check points were given. <a href={withPass(`/projects/${store.id}/report#check-points`, pass)}>Add check points</a></p>
  {/if}
</Panel>

{#if !store.noPreview}
<Panel title="Per photograph" meta="median · p95">
  <dl class="kv">
    <dt>Received to placed</dt>
    <dd>{#if store.latPlaced}{ms(store.latPlaced.median)} · {ms(store.latPlaced.p95)} <span class="unit">ms</span>{:else}<span class="unit">no data</span>{/if}</dd>
    <dt>Received to gaps</dt>
    <dd>{#if store.latGaps}{ms(store.latGaps.median)} · {ms(store.latGaps.p95)} <span class="unit">ms</span>{:else}<span class="unit">no data</span>{/if}</dd>
  </dl>
  {#if store.mockMode}<p class="note">Mock mode: VGA frames understate HEIC cost; these are not the engine's numbers.</p>{/if}
</Panel>
{/if}

{#if res.unplaced.length}
  <Panel title="Not placed" meta={String(res.unplaced.length)}>
    {#if full && !store.named}
      <p class="note source"><a href={`/projects/${store.id}/library?show=unplaced`}>Show them in the Library</a></p>
    {/if}
    <ul class="held">
      {#each res.unplaced as h (heldKey(h))}
        <li>
          <span class="mono name">{h.run_id ? `${h.run_id} · ` : ''}{h.photo_id}</span>
          {#if h.reason}<span class="faint" title={h.detail}>{h.reason.replaceAll('_', ' ')}</span>
          {:else}
            {#if h.name && h.name !== h.photo_id}<span class="faint name">{h.name}</span>{/if}
            {#if h.said}<span class="name">{h.said}</span>{/if}
          {/if}
        </li>
      {/each}
    </ul>
  </Panel>
{/if}

<style>
  /* The label column gives way, never the number. */
  .kv dd.num { white-space: nowrap; min-width: max-content; }
  /* What the number is measured in belongs to the label: there it wraps. */
  .kv dt .in { display: block; font-size: var(--fs-sm); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); margin: var(--sp-1) 0 var(--sp-2); }
  .of { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; }
  .row {
    display: flex; align-items: center; gap: var(--sp-2); width: calc(100% + var(--sp-4)); min-height: 28px; padding: 0 var(--sp-2);
    margin: 0 calc(var(--sp-2) * -1); border: 0; background: transparent; border-radius: var(--r-2); cursor: pointer;
    text-align: left; white-space: nowrap; transition: background var(--dur-fast);
  }
  .row:hover { background: var(--bg-hover); }
  .row.static { cursor: default; }
  .row.static:hover { background: transparent; }
  /* The counts take a line of their own where they do not fit beside the run: nothing is cut off. */
  .row.static { height: auto; min-height: 28px; flex-wrap: wrap; row-gap: 0; }
  .row.static .sub { display: flex; flex-wrap: wrap; justify-content: flex-end; overflow: visible; }
  .row.off { color: var(--text-faint); }
  .label { overflow-wrap: anywhere; white-space: normal; min-width: 0; }
  .sw { width: 10px; height: 10px; border-radius: var(--r-1); flex: none; }
  .sw.round { border-radius: 50%; }
  .sub { color: var(--text-faint); font-size: var(--fs-sm); overflow-wrap: anywhere; white-space: normal; min-width: 0; }
  .sub.end { margin-left: auto; font-family: var(--mono); }
  .eye { margin-left: var(--sp-2); display: inline-flex; color: var(--text-dim); }
  .eye.push { margin-left: auto; }
  .row.off .eye { opacity: .5; }
  .held { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .held li { display: grid; gap: 2px; }
  .name { overflow-wrap: anywhere; }
  .source { margin-top: var(--sp-2); }
</style>
