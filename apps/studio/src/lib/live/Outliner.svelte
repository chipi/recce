<script lang="ts">
  // The outliner (RC-M1): layers to show or hide, runs, counts, latencies, what has no place.
  import type { Layers } from '../scene.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import { heldKey, runVar } from '../model.ts';
  import Panel from '../ui/Panel.svelte';
  import Icon from '../Icon.svelte';
  import Eye from 'phosphor-svelte/lib/EyeIcon';
  import EyeSlash from 'phosphor-svelte/lib/EyeSlashIcon';

  let { store, layers = $bindable(), fullMesh }: { store: ProjectStore; layers: Layers; fullMesh: boolean } = $props();
  const s = $derived(store.s);
  const ms = (x: number) => String(Math.round(x));
  const rows = $derived.by(() => {
    // The points buffer is not reactive; its tick is.
    void store.pointsTick;
    return [
    { key: 'surface' as const, label: fullMesh ? 'Full pass mesh' : "Surface from the phone's depth", swatch: 'var(--sw-surface)', count: s.surface && !fullMesh ? `v${s.surface.version}` : '' },
    { key: 'cameras' as const, label: 'Photographs', swatch: runVar(0), count: String(store.placed.length) },
    { key: 'gaps' as const, label: 'Gap pins', swatch: 'var(--new)', count: String(store.openGaps.length) },
    { key: 'points' as const, label: 'Matched points', swatch: 'var(--sw-points)', count: (store.points.xyz.length / 3).toLocaleString() }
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
</Panel>

<Panel title="Runs" meta={String(store.perRun.length)}>
  {#each store.perRun as r, i (r.id)}
    <div class="row static" title="{r.placed} placed, {r.confirmed} confirmed by the images">
      <span class="sw round" style:background={runVar(i)}></span>
      <span class="mono">{r.id}</span>
      <span class="sub end">{r.placed} · {r.confirmed} confirmed</span>
    </div>
  {:else}
    <p class="note">No run yet. A run starts when the phone sends its first photograph.</p>
  {/each}
</Panel>

<Panel title="Photographs">
  <dl class="kv">
    <dt>Received</dt><dd>{s.received}</dd>
    <dt>Placed by the phone</dt><dd>{store.byDevice}</dd>
    <dt>Confirmed by the images</dt><dd>{store.confirmed.length}</dd>
    <dt>Agreement, median</dt><dd>{#if store.agreement === null}<span class="unit">none yet</span>{:else}{(store.agreement * 100).toFixed(1)} <span class="unit">cm</span>{/if}</dd>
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
        <li><span class="mono">{h.run_id ? `${h.run_id} · ` : ''}{h.photo_id}</span><span class="faint">{h.reason.replaceAll('_', ' ')}</span></li>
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
