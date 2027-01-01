<script lang="ts">
  // One length drawn over the 3D view like a tape measure (ADR-0052): it stays in front of the
  // surface. A model with no size gets a dashed line across it; a spot that does not fit, a ring.
  import type { StudioScene } from './scene.ts';
  import type { Drawing } from './size.ts';

  let { scene, draw, tick }: { scene: StudioScene; draw: Drawing; tick: number } = $props();

  let width = $state(0);
  const tone = $derived(draw?.kind === 'tape' ? draw.tone : draw?.kind === 'ring' ? 'warn' : 'none');
  const shape = $derived.by(() => {
    void tick;
    void width;
    if (!draw) return null;
    if (draw.kind === 'ring') return { ring: scene.projectPoint(draw.at), line: null, label: '' };
    const ends = draw.kind === 'tape' ? [draw.a, draw.b] : scene.across();
    const line = ends && scene.onScreen(ends[0], ends[1]);
    return line ? { ring: null, line, label: draw.kind === 'tape' ? draw.label : '? m' } : null;
  });
  const tape = $derived.by(() => {
    if (!shape?.line) return null;
    const [a, b] = shape.line;
    const long = Math.hypot(b.x - a.x, b.y - a.y);
    const [x, y] = long ? [-(b.y - a.y) / long, (b.x - a.x) / long] : [0, 1];
    const small = width < 520;
    const tick = small ? 9 : 16;
    const w = shape.label.length * (small ? 9 : 15) + (small ? 20 : 32);
    const h = small ? 30 : 48;
    // A short tape keeps its label above it, so that the tape is seen.
    const above = long < w + 60 ? h / 2 + tick + 6 : 0;
    const clamp = (v: number, most: number) => Math.min(Math.max(v, w / 2 + 4), Math.max(w / 2 + 4, most - w / 2 - 4));
    return {
      a,
      b,
      ticks: [a, b].map((p) => ({ x1: p.x - x * tick, y1: p.y - y * tick, x2: p.x + x * tick, y2: p.y + y * tick })),
      pill: { x: clamp((a.x + b.x) / 2, width), y: Math.max(h / 2 + 2, (a.y + b.y) / 2 - above), w, h }
    };
  });
</script>

<div class={['tape', tone]} bind:clientWidth={width} role="img" aria-label={!draw ? '' : draw.kind === 'ring' ? 'A ring around the spot on the model' : draw.kind === 'unknown' ? 'A line across the model, its length unknown' : `A length of ${draw.label} drawn on the model`}>
  <svg aria-hidden="true">
    {#if tape}
      <line class="halo" x1={tape.a.x} y1={tape.a.y} x2={tape.b.x} y2={tape.b.y} />
      <line class="stroke" x1={tape.a.x} y1={tape.a.y} x2={tape.b.x} y2={tape.b.y} />
      {#each tape.ticks as t, i (i)}
        <line class="halo" {...t} />
        <line class="stroke end" {...t} />
      {/each}
      <rect class="pill" x={tape.pill.x - tape.pill.w / 2} y={tape.pill.y - tape.pill.h / 2} width={tape.pill.w} height={tape.pill.h} rx={tape.pill.h / 2} />
      <text x={tape.pill.x} y={tape.pill.y}>{shape?.label}</text>
    {/if}
    {#if shape?.ring}
      <circle class="ringhalo" cx={shape.ring.x} cy={shape.ring.y} r="26" />
      <circle class="ring" cx={shape.ring.x} cy={shape.ring.y} r="26" />
    {/if}
  </svg>
</div>

<style>
  .tape { position: absolute; inset: 0; pointer-events: none; z-index: 1; --tape: var(--unconfirmed); --on: var(--pin-text); }
  .tape.good { --tape: var(--truth); }
  .tape.plain { --tape: var(--accent); }
  .tape.warn { --tape: var(--plan-weak); }
  :global(:root[data-theme='light']) .tape.plain { --on: #fff; }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; overflow: hidden; }
  .halo { stroke: var(--pin-stroke); stroke-width: 11; stroke-linecap: round; stroke-opacity: .75; }
  .stroke { stroke: var(--tape); stroke-width: 6; }
  .stroke.end { stroke-linecap: round; }
  .none .stroke:not(.end) { stroke-dasharray: 14 10; }
  .pill { fill: var(--tape); stroke: var(--pin-stroke); stroke-width: 2; }
  text { fill: var(--on); font: 600 28px var(--ui); text-anchor: middle; dominant-baseline: central; font-variant-numeric: tabular-nums; }
  .ringhalo { fill: none; stroke: var(--pin-stroke); stroke-width: 11; stroke-opacity: .75; }
  .ring { fill: none; stroke: var(--tape); stroke-width: 6; }
  @media (max-width: 760px) {
    text { font-size: 16px; }
    .halo { stroke-width: 8; }
    .stroke { stroke-width: 4; }
  }
</style>
