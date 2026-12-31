<script lang="ts">
  // What the check points' colours, shapes and lines mean, and which points are not drawn.
  import type { CheckResult, Unit } from './checkPoints.ts';
  import { drawnRows, lineLine, notDrawn, steps, stretch } from './checkViews.ts';

  let { result, unit }: { result: CheckResult; unit: Unit } = $props();
  const rows = $derived(drawnRows(result));
  const missing = $derived(notDrawn(result));
</script>

<div class="key" role="group" aria-label="What the check points show">
  <b>Check points: error at each, from a fit that left it out</b>
  <ul>
    {#each steps(result, unit) as s (s.step)}<li><i class={['checkmark', s.step]} aria-hidden="true">{s.step === 'far' ? '!' : ''}</i>{s.text}</li>{/each}
  </ul>
  <p>{lineLine(stretch(rows), rows.some((r) => r.survey_at))}</p>
  {#if missing.length}
    <details><summary>Not drawn ({missing.length})</summary><ul>{#each missing as m (m)}<li>{m}</li>{/each}</ul></details>
  {/if}
</div>

<style>
  .key {
    align-self: flex-start; max-width: min(100%, 340px); max-height: 40vh; overflow: auto; display: grid; gap: var(--sp-1); pointer-events: auto;
    padding: var(--sp-2) var(--sp-3); background: var(--bg-label); border: 1px solid var(--border); border-radius: var(--r-2); font-size: var(--fs-sm);
  }
  b { font-weight: 500; }
  ul { margin: 0; padding: 0; list-style: none; display: grid; gap: 2px; }
  li { display: flex; align-items: center; gap: var(--sp-2); }
  p { margin: 0; color: var(--text-dim); }
  summary { cursor: pointer; }
</style>
