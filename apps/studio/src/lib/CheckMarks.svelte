<script lang="ts">
  // Check points over the 3D view: a button at each usable point's place in the model, in the
  // shape and colour of its error, and a line towards where the survey has it.
  import { length, near, type CheckResult, type Unit } from './checkPoints.ts';
  import { drawnRows, lineEnd, stepOf, stretch } from './checkViews.ts';
  import type { StudioScene } from './scene.ts';

  let {
    scene,
    result,
    unit,
    tick,
    chosen = null,
    onpick
  }: { scene: StudioScene; result: CheckResult; unit: Unit; tick: number; chosen?: string | null; onpick: (label: string) => void } = $props();

  const factor = $derived(stretch(drawnRows(result)));
  const spots = $derived.by(() => {
    void tick;
    return drawnRows(result).flatMap((row) => {
      const at = scene.projectPoint(row.at);
      const line = row.survey_at ? scene.onScreen(row.at, lineEnd(row.at, row.survey_at, factor)) : null;
      return at ? [{ row, at, line, step: stepOf(row, result) }] : [];
    });
  });
  const KIND = { control: 'Control point', check: 'Check point', aside: 'Point set aside' };
  const says = (row: { label: string; error: number | null; role?: keyof typeof KIND | null }) =>
    `${KIND[row.role ?? 'check']} ${row.label}: ${row.error === null ? (row.role === 'control' ? 'places the model' : 'no independent figure') : `${(row.role ? near : length)(row.error, unit)} from the survey, by a fit that did not use it`}. Show its photographs`;
</script>

<div class="marks">
  <svg aria-hidden="true">
    {#each spots as s (s.row.label)}
      {#if s.line}
        <line class="halo" x1={s.line[0].x} y1={s.line[0].y} x2={s.line[1].x} y2={s.line[1].y} />
        <line class={['stroke', s.step]} x1={s.line[0].x} y1={s.line[0].y} x2={s.line[1].x} y2={s.line[1].y} />
        <circle class="end" cx={s.line[1].x} cy={s.line[1].y} r="2.5" />
      {/if}
    {/each}
  </svg>
  {#each spots as s (s.row.label)}
    <button class={[s.step, chosen === s.row.label && 'chosen']} style:left="{s.at.x}px" style:top="{s.at.y}px" aria-label={says(s.row)} title={says(s.row)} onclick={() => onpick(s.row.label)}>
      <i class={['checkmark', s.step, s.row.role !== 'check' && s.row.role]} aria-hidden="true">{s.step === 'far' ? '!' : ''}</i>
      <span class="mono" aria-hidden="true">{s.row.label}</span>
    </button>
  {/each}
</div>

<style>
  .marks { position: absolute; inset: 0; overflow: hidden; pointer-events: none; z-index: 1; }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; }
  .halo { stroke: var(--pin-stroke); stroke-width: 5; stroke-opacity: .7; }
  .stroke { stroke: var(--unconfirmed); stroke-width: 2; }
  .stroke.within { stroke: var(--plan-stand); }
  .stroke.above { stroke: var(--plan-weak); }
  .stroke.far { stroke: var(--error); }
  .end { fill: var(--pin-stroke); stroke: var(--text); stroke-width: 1; }
  /* The mark sits on the point; its label beside it. */
  button {
    position: absolute; transform: translate(-9px, -50%); display: flex; align-items: center; gap: var(--sp-1);
    border: 0; background: none; padding: 0; cursor: pointer; pointer-events: auto; touch-action: manipulation;
  }
  span { padding: 0 var(--sp-2); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-pill); font-size: var(--fs-sm); color: var(--text); white-space: nowrap; }
  .chosen { z-index: 2; }
  .chosen span { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent); }
  button:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 2px; }
</style>
