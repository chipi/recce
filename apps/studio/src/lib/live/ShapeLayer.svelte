<script lang="ts">
  // The shapes drawn on the model, as tape and pills (ADR-0052's look): lines, spots and labels in
  // screen space over the view; the coloured surfaces in the scene itself (shapeScene.ts).
  import { onMount, untrack } from 'svelte';
  import type { StudioScene } from '../scene.ts';
  import { ShapeScene, type ShapeColours } from '../shapeScene.ts';
  import { drawingOf, previewOf, spread, type Item, type V3 } from '../shapeDrawing.ts';
  import { lengthText } from '../measure.ts';
  import { prefs } from '../frame.svelte.ts';
  import type { Measurer } from '../measurer.svelte.ts';

  let { measurer, scene, tick, model, clear = 0 }: { measurer: Measurer; scene: StudioScene; tick: number; model: string; /** Height at the top that the view's own buttons cover. */ clear?: number } = $props();

  interface Drawn {
    id: string;
    name: string;
    on: boolean;
    items: Item[];
  }

  const drawn = $derived.by<Drawn[]>(() => {
    const out: Drawn[] = measurer.drawn.map((m) => ({
      id: m.id,
      name: m.name,
      on: measurer.selected === m.id,
      items: [
        { type: 'line', points: [m.a, m.b], ends: true },
        { type: 'spot', at: m.a },
        { type: 'spot', at: m.b },
        { type: 'pill', at: [(m.a[0] + m.b[0]) / 2, (m.a[1] + m.b[1]) / 2, (m.a[2] + m.b[2]) / 2], text: lengthText({ ...m, uncertainty_m: null }).text }
      ]
    }));
    for (const s of measurer.drawnShapes) {
      out.push({ id: s.id, name: s.name, on: measurer.selected === s.id, items: drawingOf(s, measurer.outlines[s.id] ?? null, measurer.up) });
    }
    // The one looked at lies over the rest.
    return out.sort((a, b) => Number(a.on) - Number(b.on));
  });
  const growing = $derived(measurer.clicking ? previewOf(measurer.bench, measurer.up) : []);
  /** While spots are being clicked the other shapes step back. */
  const busy = $derived(growing.length > 0);

  let width = $state(0);
  let height = $state(0);

  function split(points: V3[], closed: boolean): string[] {
    const paths: string[] = [];
    let path = '';
    const all = closed && points.length > 2 ? [...points, points[0]] : points;
    for (const p of all) {
      const at = scene.projectPoint(p);
      if (!at) {
        if (path) paths.push(path);
        path = '';
      } else path += `${path ? 'L' : 'M'}${at.x.toFixed(1)} ${at.y.toFixed(1)}`;
    }
    if (path) paths.push(path);
    return paths;
  }

  function flatten(items: Item[]) {
    const lines: { d: string; dashed: boolean }[] = [];
    const ticks: { x1: number; y1: number; x2: number; y2: number }[] = [];
    const spots: { x: number; y: number; first: boolean }[] = [];
    const pills: { x: number; y: number; text: string; side: 'mid' | 'over' | 'beside' }[] = [];
    for (const i of items) {
      if (i.type === 'line') {
        for (const d of split(i.points, !!i.closed)) lines.push({ d, dashed: !!i.dashed });
        const seg = i.ends ? scene.onScreen(i.points[0], i.points[1]) : null;
        if (seg) {
          const [a, b] = seg;
          const long = Math.hypot(b.x - a.x, b.y - a.y) || 1;
          const x = (-(b.y - a.y) / long) * 12;
          const y = ((b.x - a.x) / long) * 12;
          for (const p of seg) ticks.push({ x1: p.x - x, y1: p.y - y, x2: p.x + x, y2: p.y + y });
        }
      } else if (i.type === 'spot') {
        const at = scene.projectPoint(i.at);
        if (at) spots.push({ ...at, first: !!i.first });
      } else if (i.type === 'pill') {
        const at = scene.projectPoint(i.at);
        if (!at) continue;
        const over = i.over?.map((p) => scene.projectPoint(p)).filter((p) => !!p);
        if (over?.length) {
          const xs = over.map((p) => p.x);
          pills.push({ x: (Math.min(...xs) + Math.max(...xs)) / 2, y: Math.min(...over.map((p) => p.y)) - 34, text: i.text, side: 'over' });
        } else {
          // On a tape, unless the tape is too short on the screen to be seen round its figure.
          const line = items.find((x) => x.type === 'line' && x.ends);
          const seg = line?.type === 'line' ? scene.onScreen(line.points[0], line.points[1]) : null;
          const short = !i.beside && seg && Math.hypot(seg[1].x - seg[0].x, seg[1].y - seg[0].y) < 190;
          pills.push({ x: at.x, y: short ? Math.min(seg[0].y, seg[1].y) - 34 : at.y, text: i.text, side: i.beside ? 'beside' : 'mid' });
        }
      }
    }
    return { lines, ticks, spots, pills };
  }

  const screen = $derived.by(() => {
    void tick;
    void width;
    void height;
    // Only the one looked at shows its spots and ticks; the others are its lines and figure.
    const shapes = drawn.map((s) => {
      const flat = flatten(s.items);
      return { ...s, ...flat, spots: s.on ? flat.spots : [], ticks: s.on ? flat.ticks : [] };
    });
    // Labels clear of one another, by about the room their letters take.
    const all = shapes.flatMap((s) => s.pills.map((p) => ({ p, w: p.text.length * (s.on ? 14 : 7) + (s.on ? 34 : 18), h: s.on ? 44 : 22 })));
    spread(all.map((a) => ({ x: a.p.x + (a.p.side === 'beside' ? 14 + a.w / 2 : 0), y: a.p.y, w: a.w, h: a.h }))).forEach((at, i) => (all[i].p.y = at.y));
    return { shapes, growing: flatten(growing) };
  });
  const clampX = (x: number) => Math.min(Math.max(x, 48), Math.max(48, width - 48));
  const clampY = (y: number) => Math.min(Math.max(y, clear + 26), Math.max(clear + 26, height - 22));

  let surfaces: ShapeScene | null = $state.raw(null);
  onMount(() => {
    const made = new ShapeScene(scene.extras);
    surfaces = made;
    return () => made.dispose();
  });
  function colours(): ShapeColours {
    const css = getComputedStyle(document.documentElement);
    const of = (name: string) => css.getPropertyValue(name).trim();
    return { above: of('--plan-weak'), below: of('--accent'), area: of('--truth'), sheet: of('--unconfirmed'), hatch: of('--pin-stroke') };
  }
  // Only the looked-at shape is filled: several tints over one another say nothing.
  const fills = $derived([...(busy ? [] : (drawn.find((s) => s.on)?.items ?? [])), ...growing].filter((i) => !['line', 'spot', 'pill'].includes(i.type)));
  const filled = $derived(JSON.stringify(fills));
  $effect(() => {
    void filled;
    void prefs.theme;
    void model;
    const made = surfaces;
    untrack(() => made?.draw(fills, scene.surfaceShown, colours()));
  });
</script>

<div class="shapes" bind:clientWidth={width} bind:clientHeight={height}>
  <svg aria-hidden="true">
    {#each screen.shapes as s (s.id)}
      <g class={['shape', s.on && 'on', busy && 'back']}>
        {#each s.lines as l, i (i)}<path class={['halo', l.dashed && 'dashed']} d={l.d} /><path class={['stroke', l.dashed && 'dashed']} d={l.d} />{/each}
        {#each s.ticks as t, i (i)}<line class="halo" {...t} /><line class="stroke" {...t} />{/each}
        {#each s.spots as p, i (i)}<circle class="spot" cx={p.x} cy={p.y} r="5" />{/each}
      </g>
    {/each}
    <g class="shape on growing">
      {#each screen.growing.lines as l, i (i)}<path class={['halo', l.dashed && 'dashed']} d={l.d} /><path class={['stroke', l.dashed && 'dashed']} d={l.d} />{/each}
      {#each screen.growing.spots as p, i (i)}
        {#if p.first && screen.growing.spots.length >= 3}<circle class="close" cx={p.x} cy={p.y} r="13" />{/if}
        <circle class="spot" cx={p.x} cy={p.y} r="6" />
      {/each}
    </g>
  </svg>
  {#if !busy}
    {#each screen.shapes as s (s.id)}
      {#each s.pills as p, i (i)}
        <button class={['pill', p.side, s.on && 'on']} style:left="{clampX(p.x)}px" style:top="{clampY(p.y)}px" aria-pressed={s.on} aria-label="{s.name}: {p.text}" title={s.name} onclick={() => measurer.select(s.id)}>{p.text}</button>
      {/each}
    {/each}
  {/if}
</div>

<style>
  .shapes { position: absolute; inset: 0; pointer-events: none; overflow: hidden; z-index: 1; --tape: var(--accent); }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; }
  path { fill: none; stroke-linejoin: round; stroke-linecap: round; }
  .halo { stroke: var(--pin-stroke); stroke-width: 6; stroke-opacity: .7; }
  .stroke { stroke: var(--tape); stroke-width: 3; }
  .on .halo { stroke-width: 10; }
  .on .stroke { stroke: var(--truth); stroke-width: 5; }
  .dashed { stroke-dasharray: 10 9; }
  .halo.dashed { stroke-opacity: .45; }
  .shape:not(.on) { opacity: .6; }
  .shape.back { opacity: .3; }
  .spot { fill: var(--tape); stroke: var(--pin-stroke); stroke-width: 2; }
  .on .spot { fill: var(--truth); }
  .close { fill: none; stroke: var(--truth); stroke-width: 3; }
  .pill {
    position: absolute; transform: translate(-50%, -50%); pointer-events: auto; white-space: nowrap; cursor: pointer; font: 600 14px var(--ui);
    font-variant-numeric: tabular-nums; min-height: 30px; padding: 0 var(--sp-3); border-radius: var(--r-pill); border: 2px solid var(--pin-stroke);
    background: var(--tape); color: var(--pin-text);
  }
  .pill::after { content: ''; position: absolute; inset: -8px 0; }
  .pill.beside { transform: translate(14px, -50%); }
  .pill:not(.on) { font-size: 12px; min-height: 22px; padding: 0 var(--sp-2); opacity: .85; }
  .pill.on { background: var(--truth); font-size: 24px; min-height: 44px; padding: 0 var(--sp-4); z-index: 1; }
  :global(:root[data-theme='light']) .pill:not(.on) { color: #fff; }
  .pill:focus-visible { outline: 3px solid var(--text); outline-offset: 2px; }
  @media (max-width: 760px) {
    .pill.on { font-size: 16px; min-height: 34px; }
    .on .halo { stroke-width: 8; }
    .on .stroke { stroke-width: 4; }
  }
</style>
