<script lang="ts">
  // What measuring draws over the 3D view: the lines, their lengths, the hint while the tool is
  // on, and the form that gives the model its size from two points. Screen space, so a line and
  // its label keep their size however the view zooms.
  import { lengthText, placeLabel, UNITS } from '../measure.ts';
  import type { Measurer } from '../measurer.svelte.ts';
  import type { StudioScene } from '../scene.ts';
  import Icon from '../Icon.svelte';
  import Ruler from 'phosphor-svelte/lib/RulerIcon';

  let { measurer, scene, tick }: { measurer: Measurer; scene: StudioScene; tick: number } = $props();

  let width = $state(0);
  let height = $state(0);
  let wide = $state<Record<string, number>>({});
  let high = $state<Record<string, number>>({});

  const lines = $derived.by(() => {
    void tick;
    return measurer.drawn.flatMap((m) => {
      const seg = scene.onScreen(m.a, m.b);
      return seg ? [{ m, a: seg[0], b: seg[1], on: measurer.selected === m.id }] : [];
    });
  });
  const first = $derived.by(() => {
    void tick;
    const p = measurer.tool.first;
    return p ? (scene.onScreen(p.point, p.point)?.[0] ?? null) : null;
  });
  const labels = $derived(
    lines.map((l) => ({ ...l, at: placeLabel(l.a, l.b, { w: wide[l.m.id] ?? 72, h: high[l.m.id] ?? 28 }, { w: width, h: height }) }))
  );
  const hint = $derived(
    !measurer.tool.on
      ? ''
      : !measurer.available
        ? 'A mesh is needed to measure on'
        : measurer.tool.first
          ? 'Pick the second point (Esc cancels)'
          : 'Pick a point on the model'
  );

  function save(e: Event) {
    e.preventDefault();
    void measurer.saveSize();
  }
</script>

<div class="layer" bind:clientWidth={width} bind:clientHeight={height}>
  <svg aria-hidden="true">
    {#each lines as l (l.m.id)}
      <g class={[l.on && 'on']}>
        <line class="halo" x1={l.a.x} y1={l.a.y} x2={l.b.x} y2={l.b.y} />
        <line class="stroke" x1={l.a.x} y1={l.a.y} x2={l.b.x} y2={l.b.y} />
        <circle cx={l.a.x} cy={l.a.y} r="4" />
        <circle cx={l.b.x} cy={l.b.y} r="4" />
      </g>
    {/each}
    {#if first}<g class="on"><circle cx={first.x} cy={first.y} r="5" /></g>{/if}
  </svg>

  {#each labels as l (l.m.id)}
    {const said = $derived(lengthText(l.m))}
    <div class={['pill', l.on && 'on']} style:left="{l.at.x}px" style:top="{l.at.y}px" bind:offsetWidth={wide[l.m.id]} bind:offsetHeight={high[l.m.id]}>
      <button class="value" onclick={() => (measurer.selected = l.m.id)} title={l.m.name} aria-pressed={l.on}>
        <span class={['mono', !said.known && 'faint']}>{said.text}</span>
      </button>
      {#if l.on && !said.known}
        <button class="act" onclick={() => measurer.sizeFrom(l.m)}>Set the size from this…</button>
      {/if}
    </div>
  {/each}

  {#if measurer.form}
    {const f = $derived(measurer.form)}
    <form class="size" onsubmit={save} aria-label="Size from a distance">
      <b><Icon of={Ruler} />The real distance between these two points</b>
      <div class="line">
        <!-- svelte-ignore a11y_autofocus -->
        <input class="input mono distance" inputmode="decimal" autocomplete="off" aria-label="Distance" placeholder="2.45" autofocus required bind:value={f.distance} />
        <select class="input" aria-label="Unit" bind:value={f.unit}>
          {#each UNITS as u (u)}<option value={u}>{u}</option>{/each}
        </select>
        <label class="tolerance" title="How far off the figure may be, in the same unit, as a ± shown here means it: 19 times in 20. Empty: one unit of the last digit typed, at most 2%">
          ±<input class="input mono" inputmode="decimal" autocomplete="off" aria-label="Tolerance" placeholder="auto" bind:value={f.sigma} />
        </label>
      </div>
      <input class="input" maxlength="500" aria-label="Note" placeholder="Note (what was measured)" bind:value={f.note} />
      {#if measurer.error}<p class="err">{measurer.error}</p>{/if}
      <div class="line end">
        <button class="btn" type="button" onclick={() => (measurer.form = null)}>Cancel</button>
        <button class="btn primary" type="submit" disabled={measurer.busy || !f.distance.trim()}>Set the size</button>
      </div>
    </form>
  {:else if hint}
    <p class="hint" role="status">{hint}</p>
  {/if}
</div>

<style>
  .layer { position: absolute; inset: 0; pointer-events: none; overflow: hidden; }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; }
  .halo { stroke: var(--pin-stroke); stroke-width: 5; stroke-opacity: .65; stroke-linecap: round; }
  .stroke { stroke: var(--new); stroke-width: 2; }
  circle { fill: var(--new); stroke: var(--pin-stroke); stroke-width: 1.5; }
  .on .stroke { stroke: var(--accent); stroke-width: 3; }
  .on circle { fill: var(--accent); }
  .pill {
    position: absolute; transform: translate(-50%, -50%); display: flex; align-items: center; gap: var(--sp-1); white-space: nowrap;
    background: var(--bg-panel); border: 1px solid var(--border-strong); border-radius: var(--r-pill); padding: 2px; pointer-events: auto;
    box-shadow: var(--seg-shadow);
  }
  .pill.on { border-color: var(--accent); z-index: 1; }
  .pill button { border: 0; background: transparent; border-radius: var(--r-pill); height: 24px; padding: 0 var(--sp-3); cursor: pointer; }
  .pill .act { background: var(--accent-soft); color: var(--text); font-size: var(--fs-sm); }
  .hint, .size {
    position: absolute; left: 50%; transform: translateX(-50%); bottom: 56px; margin: 0; background: var(--bg-panel);
    border: 1px solid var(--border-strong); box-shadow: var(--shadow-pop);
  }
  .hint { padding: var(--sp-2) var(--sp-4); border-radius: var(--r-pill); font-size: var(--fs-sm); max-width: calc(100% - var(--sp-6)); text-align: center; width: max-content; }
  .size { display: grid; gap: var(--sp-2); padding: var(--sp-3); border-radius: var(--r-3); width: 340px; max-width: calc(100% - var(--sp-4)); pointer-events: auto; z-index: 3; }
  .size b { display: flex; align-items: center; gap: var(--sp-2); font-weight: 500; }
  .line { display: flex; gap: var(--sp-2); align-items: center; }
  .line.end { justify-content: flex-end; }
  .size .input, .size .btn { height: 36px; }
  .size .input { width: 100%; min-width: 0; }
  .distance { flex: 1; }
  .size select.input { width: 76px; flex: none; }
  .size .tolerance .input { flex: 1; }
  .tolerance { display: flex; align-items: center; gap: var(--sp-1); color: var(--text-dim); width: 96px; flex: none; }
  .err { color: var(--error-ink); font-size: var(--fs-sm); margin: 0; }
  @media (max-width: 760px) { .hint, .size { bottom: var(--sp-3); } }
</style>
