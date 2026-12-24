<script lang="ts">
  // Two renderings of one photograph, the second clipped by a divider dragged across it.
  import { clamp } from '../develop.ts';

  let { before, after, busy = false }: { before: string; after: string; busy?: boolean } = $props();
  let pct = $state(50);
  let ratio = $state(1.5);
  let dragging = false;

  function follow(e: PointerEvent) {
    const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
    pct = Math.round(clamp(((e.clientX - box.left) / box.width) * 100, 0, 100));
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions: the range input inside is the keyboard's way -->
<div
  class="compare"
  style:aspect-ratio={ratio}
  style:max-width="calc(70vh * {ratio})"
  onpointerdown={(e) => {
    dragging = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    follow(e);
  }}
  onpointermove={(e) => dragging && follow(e)}
  onpointerup={() => (dragging = false)}
  onpointercancel={() => (dragging = false)}
>
  <img src={before} alt="The photograph as imported" draggable="false" onload={(e) => { const i = e.currentTarget as HTMLImageElement; ratio = i.naturalWidth / i.naturalHeight; }} />
  <img src={after} alt="The photograph developed" draggable="false" style:clip-path="inset(0 0 0 {pct}%)" />
  <input type="range" min="0" max="100" step="1" bind:value={pct} aria-label="Compare divider: as imported on the left, developed on the right" />
  <span class="line" style:left="{pct}%" aria-hidden="true"><span class="knob">↔</span></span>
  <span class="tag left">As imported</span>
  <span class="tag right">Developed</span>
  {#if busy}<span class="tag busy" role="status">updating</span>{/if}
</div>

<style>
  .compare {
    position: relative; width: 100%; margin: 0 auto; overflow: hidden; border: 1px solid var(--border); border-radius: var(--r-3);
    background: var(--bg-raised); cursor: ew-resize; touch-action: pan-y; user-select: none;
  }
  img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
  /* Operable by keyboard only: the pointer drags the whole photograph. */
  input { position: absolute; left: 0; bottom: 0; width: 100%; opacity: 0; pointer-events: none; margin: 0; }
  .line { position: absolute; top: 0; bottom: 0; width: 2px; margin-left: -1px; background: var(--on-photo); box-shadow: 0 0 0 1px rgba(0, 0, 0, .4); }
  .knob {
    position: absolute; top: 50%; left: 50%; width: 36px; height: 36px; margin: -18px 0 0 -18px; border-radius: 50%;
    background: var(--on-photo); color: #0b0d10; display: flex; align-items: center; justify-content: center; font-weight: 600;
  }
  input:focus-visible ~ .line .knob { outline: 3px solid var(--accent); outline-offset: 2px; }
  .tag { position: absolute; top: var(--sp-3); padding: 3px var(--sp-2); border-radius: var(--r-1); background: var(--bg-label); font-size: var(--fs-sm); pointer-events: none; }
  .left { left: var(--sp-3); }
  .right { right: var(--sp-3); }
  .busy { top: auto; bottom: var(--sp-3); right: var(--sp-3); color: var(--text-dim); }
</style>
