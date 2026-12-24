<script lang="ts">
  // One tone curve on a square: click adds a point, drag or arrow keys move it, double click or
  // Delete removes it. The other channels' curves are drawn faintly behind.
  import { tick } from 'svelte';
  import type { CurvePoint } from '../api.ts';
  import { MAX_POINTS, addPoint, clamp, curvePath, isIdentity, movePoint, removePoint } from '../develop.ts';

  type Other = { points: CurvePoint[]; color: string };
  let {
    points,
    others = [],
    color,
    label,
    onchange
  }: { points: CurvePoint[]; others?: Other[]; color: string; label: string; onchange: (p: CurvePoint[]) => void } = $props();

  const SIZE = 260;
  const PAD = 8;
  const HIT = 12;
  let svg = $state<SVGSVGElement>();
  let dragging = -1;

  function at(e: MouseEvent) {
    const box = svg!.getBoundingClientRect();
    const view = SIZE + 2 * PAD;
    const x = (((e.clientX - box.left) / box.width) * view - PAD) / SIZE;
    const y = 1 - (((e.clientY - box.top) / box.height) * view - PAD) / SIZE;
    return { x, y };
  }
  function near(x: number, y: number): number {
    let best = -1, least = HIT / SIZE;
    points.forEach((p, i) => {
      const d = Math.hypot(p[0] - x, p[1] - y);
      if (d <= least) [best, least] = [i, d];
    });
    return best;
  }
  const focus = async (i: number) => {
    await tick();
    svg?.querySelectorAll<SVGCircleElement>('.point')[i]?.focus();
  };

  function down(e: PointerEvent) {
    if (e.button !== 0) return;
    e.preventDefault();
    const { x, y } = at(e);
    let i = near(x, y);
    if (i < 0) {
      const added = addPoint(points, clamp(x, 0, 1), clamp(y, 0, 1));
      if (!added) return;
      onchange(added.points);
      i = added.index;
    }
    dragging = i;
    svg!.setPointerCapture(e.pointerId);
    void focus(i);
  }
  function move(e: PointerEvent) {
    if (dragging < 0 || dragging >= points.length) return;
    const { x, y } = at(e);
    onchange(movePoint(points, dragging, x, y));
  }
  function remove(i: number) {
    const next = removePoint(points, i);
    if (next === points) return;
    onchange(next);
    void focus(i - 1);
  }
  function keys(e: KeyboardEvent, i: number) {
    const step = e.shiftKey ? 0.05 : 0.01;
    const dx = e.key === 'ArrowRight' ? step : e.key === 'ArrowLeft' ? -step : 0;
    const dy = e.key === 'ArrowUp' ? step : e.key === 'ArrowDown' ? -step : 0;
    if (dx || dy) onchange(movePoint(points, i, points[i][0] + dx, points[i][1] + dy));
    else if (e.key === 'Delete' || e.key === 'Backspace') remove(i);
    else if (e.key === 'Enter') {
      // The keyboard's way to add: halfway to the next point.
      const j = Math.min(i, points.length - 2);
      const added = addPoint(points, (points[j][0] + points[j + 1][0]) / 2, (points[j][1] + points[j + 1][1]) / 2);
      if (!added) return;
      onchange(added.points);
      void focus(added.index);
    } else return;
    e.preventDefault();
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions: the points inside are the keyboard's way -->
<svg
  bind:this={svg}
  viewBox="{-PAD} {-PAD} {SIZE + 2 * PAD} {SIZE + 2 * PAD}"
  onpointerdown={down}
  onpointermove={move}
  onpointerup={() => (dragging = -1)}
  onpointercancel={() => (dragging = -1)}
  ondblclick={(e) => { const { x, y } = at(e); const i = near(x, y); if (i >= 0) remove(i); }}
  aria-label="{label} tone curve, {points.length} of {MAX_POINTS} points. Arrows move a point, Enter adds one, Delete removes it."
  role="group"
>
  <rect width={SIZE} height={SIZE} class="field" />
  {#each [1, 2, 3] as n (n)}
    <line x1={(n * SIZE) / 4} x2={(n * SIZE) / 4} y1="0" y2={SIZE} class="grid" />
    <line y1={(n * SIZE) / 4} y2={(n * SIZE) / 4} x1="0" x2={SIZE} class="grid" />
  {/each}
  {#each others as o (o.color)}
    {#if !isIdentity(o.points)}<path d={curvePath(o.points, SIZE)} class="other" style:stroke={o.color} />{/if}
  {/each}
  <path d={curvePath(points, SIZE)} class="line" style:stroke={color} />
  {#each points as p, i (i)}
    <circle
      class="point"
      cx={p[0] * SIZE}
      cy={(1 - p[1]) * SIZE}
      r="6"
      tabindex="0"
      role="button"
      aria-label="Point {i + 1} of {points.length}: input {Math.round(p[0] * 100)}, output {Math.round(p[1] * 100)}"
      style:stroke={color}
      onkeydown={(e) => keys(e, i)}
    />
  {/each}
</svg>

<style>
  svg { display: block; width: 100%; max-width: 276px; aspect-ratio: 1; justify-self: center; touch-action: none; cursor: crosshair; user-select: none; }
  .field { fill: var(--bg-field); stroke: var(--border-strong); }
  .grid { stroke: var(--border-strong); stroke-width: 1; opacity: .6; }
  path { fill: none; stroke-width: 2; }
  .other { opacity: .35; }
  .point { fill: var(--bg-panel); stroke-width: 2; cursor: grab; outline: none; }
  .point:focus-visible { fill: var(--accent); r: 8px; }
</style>
