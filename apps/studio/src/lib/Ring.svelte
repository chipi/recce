<script lang="ts">
  // The coverage ring (RC-05 section 7.3): 12 sectors of 30 degrees, filled where photographs saw it.
  let { seen, size = 44 }: { seen: number[]; size?: number } = $props();
  const max = $derived(Math.max(1, ...seen));
  const r = 20;
  function arc(i: number, n: number) {
    const a0 = ((i / n) * 360 - 90) * (Math.PI / 180);
    const a1 = (((i + 1) / n) * 360 - 90 - 1.5) * (Math.PI / 180);
    const p = (a: number, rr: number) => `${24 + rr * Math.cos(a)} ${24 + rr * Math.sin(a)}`;
    return `M${p(a0, 11)} L${p(a0, r)} A${r} ${r} 0 0 1 ${p(a1, r)} L${p(a1, 11)} A11 11 0 0 0 ${p(a0, 11)}Z`;
  }
</script>

<svg width={size} height={size} viewBox="0 0 48 48" role="img" aria-label="Coverage ring: sectors with photographs {seen.filter((s) => s > 0).length} of {seen.length}">
  {#each seen as s, i}
    <path d={arc(i, seen.length)} fill={s > 0 ? 'var(--accent)' : 'var(--bg-hover)'} opacity={s > 0 ? 0.35 + 0.65 * (s / max) : 1} />
  {/each}
</svg>
