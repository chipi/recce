<script lang="ts">
  // The form that gives the model its size from two points, over the view.
  import { UNITS } from '../measure.ts';
  import type { Measurer } from '../measurer.svelte.ts';
  import Icon from '../Icon.svelte';
  import Ruler from 'phosphor-svelte/lib/RulerIcon';

  let { measurer }: { measurer: Measurer } = $props();

  function save(e: Event) {
    e.preventDefault();
    void measurer.saveSize();
  }
</script>

<div class="layer">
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
  {/if}
</div>

<style>
  .layer { position: absolute; inset: 0; pointer-events: none; overflow: hidden; z-index: 3; }
  .size {
    position: absolute; left: 50%; transform: translateX(-50%); bottom: var(--sp-4); margin: 0; background: var(--bg-panel);
    border: 1px solid var(--border-strong); box-shadow: var(--shadow-pop);
    display: grid; gap: var(--sp-2); padding: var(--sp-3); border-radius: var(--r-3); width: 340px; max-width: calc(100% - var(--sp-4)); pointer-events: auto;
  }
  .size b { display: flex; align-items: center; gap: var(--sp-2); font-weight: 500; }
  .line { display: flex; gap: var(--sp-2); align-items: center; }
  .line.end { justify-content: flex-end; }
  .size .input, .size .btn { height: 44px; }
  .size .input { width: 100%; min-width: 0; }
  .distance { flex: 1; }
  .size select.input { width: 76px; flex: none; }
  .size .tolerance .input { flex: 1; }
  .tolerance { display: flex; align-items: center; gap: var(--sp-1); color: var(--text-dim); width: 96px; flex: none; }
  .err { color: var(--error-ink); font-size: var(--fs-sm); margin: 0; }
</style>
