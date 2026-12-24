<script lang="ts">
  // The tones of a shown photograph: red, green and blue over each other, and how much of it is
  // clipped to black or to white. Read from the image itself, at a small size.
  let { src, label = 'Histogram' }: { src: string; label?: string } = $props();
  const W = 256, H = 96;
  let paths = $state<string[]>([]);
  let clipped = $state({ dark: 0, bright: 0 });

  $effect(() => {
    const url = src;
    if (!url) return;
    const img = new Image();
    let stale = false;
    img.onload = () => {
      if (stale) return;
      const w = 320, h = Math.max(1, Math.round((img.naturalHeight / img.naturalWidth) * w));
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      if (!ctx) return;
      ctx.drawImage(img, 0, 0, w, h);
      const px = ctx.getImageData(0, 0, w, h).data;
      const bins = [new Uint32Array(256), new Uint32Array(256), new Uint32Array(256)];
      let dark = 0, bright = 0;
      for (let i = 0; i < px.length; i += 4) {
        bins[0][px[i]]++, bins[1][px[i + 1]]++, bins[2][px[i + 2]]++;
        const top = Math.max(px[i], px[i + 1], px[i + 2]), low = Math.min(px[i], px[i + 1], px[i + 2]);
        if (top <= 2) dark++;
        if (low >= 253) bright++;
      }
      const n = px.length / 4;
      // The ends would dwarf the rest when a photograph clips; they are reported in words instead.
      const peak = Math.max(1, ...bins.map((b) => Math.max(...b.subarray(3, 253))));
      paths = bins.map((b) => {
        let d = `M0 ${H}`;
        for (let x = 0; x < 256; x++) d += ` L${x} ${(H - Math.min(1, b[x] / peak) * H).toFixed(1)}`;
        return `${d} L${W - 1} ${H} Z`;
      });
      clipped = { dark: dark / n, bright: bright / n };
    };
    img.src = url;
    return () => (stale = true);
  });
  const pct = (v: number) => (v < 0.0005 ? 'none' : `${(v * 100).toFixed(v < 0.01 ? 2 : 1)}%`);
</script>

<figure class="histogram">
  <svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" role="img" aria-label="{label}: black clipped {pct(clipped.dark)}, white clipped {pct(clipped.bright)}">
    {#each paths as d, i (i)}<path {d} class={['r', 'g', 'b'][i]} />{/each}
  </svg>
  <figcaption>
    <span class={[clipped.dark >= 0.01 && 'warn']}>Black clipped <b>{pct(clipped.dark)}</b></span>
    <span class={[clipped.bright >= 0.01 && 'warn']}>White clipped <b>{pct(clipped.bright)}</b></span>
  </figcaption>
</figure>

<style>
  .histogram { margin: 0; display: grid; gap: var(--sp-2); min-width: 0; }
  svg { width: 100%; height: 96px; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-2); display: block; }
  path { mix-blend-mode: screen; opacity: .75; }
  :global(:root[data-theme='light']) .histogram path { mix-blend-mode: multiply; }
  .r { fill: var(--ch-red); }
  .g { fill: var(--ch-green); }
  .b { fill: var(--ch-blue); }
  figcaption { display: flex; justify-content: space-between; gap: var(--sp-3); font-size: var(--fs-sm); color: var(--text-dim); }
  figcaption b { color: var(--text); font-weight: 500; font-family: var(--mono); }
  .warn b { color: var(--warn-ink); }
</style>
