<script lang="ts">
  // A cut seen square on: its outline with the gaps as gaps, how wide and how high, and a line of
  // a round length for scale.
  import { amount, type Figure } from '../shapeCard.ts';
  import { niceStep, type Flat } from '../shapeDrawing.ts';

  let { flat, width, height, name }: { flat: Flat; width: Figure; height: Figure; name: string } = $props();

  const BOX = { w: 360, h: 210 };
  const PAD = { l: 64, r: 16, t: 14, b: 62 };
  const ink = { ink: '#1b2330', paper: '#ffffff', dim: '#5d6677' };
  const k = $derived(Math.min((BOX.w - PAD.l - PAD.r) / (flat.width || 1), (BOX.h - PAD.t - PAD.b) / (flat.height || 1)));
  const drawn = $derived({ w: flat.width * k, h: flat.height * k });
  const left = $derived(PAD.l + (BOX.w - PAD.l - PAD.r - drawn.w) / 2);
  const top = $derived(PAD.t + (BOX.h - PAD.t - PAD.b - drawn.h) / 2);
  const paths = $derived(flat.lines.map((l) => 'M' + l.map(([x, y]) => `${(left + x * k).toFixed(1)} ${(top + y * k).toFixed(1)}`).join('L')));
  /** Pixels a metre, from the service's own width; none where there is no size. */
  const scale = $derived.by(() => {
    if (width.unit !== 'm' || !width.value) return null;
    const step = niceStep(width.value);
    return { step, px: (step / width.value) * drawn.w };
  });
  const wide = $derived(width.value === null ? '' : amount(width.value, width.unit, width.plus_minus));
  const high = $derived(height.value === null ? '' : amount(height.value, height.unit, height.plus_minus));
  let svg = $state<SVGSVGElement>();

  function save() {
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg!)], { type: 'image/svg+xml' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${name.replace(/[^\p{L}\p{N} _-]+/gu, '') || 'cut'}.svg`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }
</script>

<figure>
  <svg bind:this={svg} xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {BOX.w} {BOX.h}" width={BOX.w} height={BOX.h} role="img" aria-label="The cut seen square on, {wide} wide and {high} high" font-family="sans-serif" font-size="15">
    <rect width={BOX.w} height={BOX.h} rx="8" fill={ink.paper} />
    {#each paths as d, i (i)}<path {d} fill="none" stroke={ink.ink} stroke-width="3" stroke-linejoin="round" stroke-linecap="round" />{/each}
    <path d="M{left} {top + drawn.h + 14}h{drawn.w}m0 -6v12m{-drawn.w} -12v12" fill="none" stroke={ink.dim} stroke-width="1.5" />
    <text x={left + drawn.w / 2} y={top + drawn.h + 34} text-anchor="middle" fill={ink.ink} font-weight="bold">{wide}</text>
    <path d="M{left - 14} {top}v{drawn.h}m-6 0h12m-12 {-drawn.h}h12" fill="none" stroke={ink.dim} stroke-width="1.5" />
    <text x={left - 24} y={top + drawn.h / 2} text-anchor="middle" transform="rotate(-90 {left - 24} {top + drawn.h / 2})" fill={ink.ink} font-weight="bold">{high}</text>
    {#if scale}
      <path d="M{BOX.w - PAD.r - scale.px} {BOX.h - 12}h{scale.px}m0 -5v5m{-scale.px} -5v5" fill="none" stroke={ink.ink} stroke-width="3" />
      <text x={BOX.w - PAD.r - scale.px - 8} y={BOX.h - 9} text-anchor="end" fill={ink.dim} font-size="13">{scale.step} m</text>
    {/if}
  </svg>
  <button class="alt" onclick={save}>Save picture</button>
</figure>

<style>
  figure { margin: 0; display: grid; gap: var(--sp-2); justify-items: start; min-width: 0; }
  svg { max-width: 100%; height: auto; border: 1px solid var(--border); border-radius: var(--r-3); }
  button { font: inherit; font-size: var(--fs-lg); min-height: 44px; padding: 0 var(--sp-4); border-radius: var(--r-3); cursor: pointer; background: var(--bg-hover); color: var(--text); border: 1px solid var(--border); }
  button:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 2px; }
</style>
