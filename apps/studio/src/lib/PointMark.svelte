<script lang="ts">
  // The three marks on a photograph, apart by shape and by colour, each with a dark edge so that
  // it reads on any picture. The colours are the photograph's, not the theme's.
  import type { MarkKind, Px } from './checkViews.ts';

  let { kind, at, px }: { kind: MarkKind; at: Px; px: number } = $props();
  const [x, y] = $derived(at);
  const d = $derived(
    kind === 'given'
      ? `M ${x - 14 * px} ${y} H ${x - 3 * px} M ${x + 3 * px} ${y} H ${x + 14 * px} M ${x} ${y - 14 * px} V ${y - 3 * px} M ${x} ${y + 3 * px} V ${y + 14 * px}`
      : kind === 'model'
        ? `M ${x - 9 * px} ${y} a ${9 * px} ${9 * px} 0 1 0 ${18 * px} 0 a ${9 * px} ${9 * px} 0 1 0 ${-18 * px} 0`
        : `M ${x - 7 * px} ${y - 7 * px} h ${14 * px} v ${14 * px} h ${-14 * px} Z`
  );
</script>

<g class={kind}>
  <path class="edge" {d} />
  <path class="line" {d} />
</g>

<style>
  path { fill: none; vector-effect: non-scaling-stroke; }
  .edge { stroke: #000; stroke-width: 4.5; stroke-opacity: .7; }
  .line { stroke-width: 2; }
  .given .line { stroke: #ffd400; }
  .model .line { stroke: #00d8ff; }
  .survey .line { stroke: #ff5ad1; }
</style>
