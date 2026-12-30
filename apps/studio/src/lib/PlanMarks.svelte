<script lang="ts">
  // The numbered marks of the plan, over the 3D view: buttons, so that they keep their size on
  // screen, take the keyboard and are read out.
  import { declutter, type Mark } from './plan.ts';
  import type { StudioScene } from './scene.ts';

  let {
    scene,
    marks,
    tick,
    lifted = null,
    large = false,
    says,
    onpick,
    onlift
  }: {
    scene: StudioScene;
    marks: Mark[];
    /** Counts the frames in which the view moved. */
    tick: number;
    lifted?: string | null;
    large?: boolean;
    /** What a mark's task asks, for its name. */
    says: (id: string) => string;
    onpick: (id: string) => void;
    onlift?: (id: string | null) => void;
  } = $props();

  const spots = $derived.by(() => {
    void tick;
    const seen = marks.flatMap((m) => {
      const at = scene.projectPoint(m.at);
      return at ? [{ mark: m, at }] : [];
    });
    const placed = declutter(seen.map((s) => s.at), large ? 42 : 30);
    return seen.map((s, i) => ({ ...s, to: placed[i] }));
  });
</script>

<div class={['marks', large && 'large']}>
  <svg aria-hidden="true">
    {#each spots as s (s.mark.key)}
      {#if Math.hypot(s.to.x - s.at.x, s.to.y - s.at.y) > 4}<line x1={s.at.x} y1={s.at.y} x2={s.to.x} y2={s.to.y} />{/if}
    {/each}
  </svg>
  {#each spots as s (s.mark.key)}
    <button
      class={[s.mark.state === 'fixed' && 'fixed', s.mark.id === lifted && 'lifted']}
      style:left="{s.to.x}px"
      style:top="{s.to.y}px"
      aria-label={s.mark.state === 'fixed' ? `${s.mark.number}, fixed: ${says(s.mark.id)}` : `${s.mark.number}: ${says(s.mark.id)}`}
      onclick={() => onpick(s.mark.id)}
      onpointerenter={() => onlift?.(s.mark.id)}
      onpointerleave={() => onlift?.(null)}
      onfocus={() => onlift?.(s.mark.id)}
      onblur={() => onlift?.(null)}
    >{s.mark.number}{#if s.mark.state === 'fixed'}<i aria-hidden="true">✓</i>{/if}</button>
  {/each}
</div>

<style>
  .marks { position: absolute; inset: 0; overflow: hidden; pointer-events: none; z-index: 1; --mark: 26px; }
  .marks.large { --mark: 38px; }
  svg { position: absolute; inset: 0; width: 100%; height: 100%; }
  line { stroke: var(--plan-weak); stroke-width: 1.5; }
  button {
    position: absolute; width: var(--mark); height: var(--mark); margin: calc(var(--mark) / -2) 0 0 calc(var(--mark) / -2); padding: 0;
    display: grid; place-items: center; border-radius: 50%; border: 2px solid var(--pin-stroke); background: var(--plan-weak); color: var(--plan-ink);
    font: 600 13px var(--mono); cursor: pointer; pointer-events: auto; touch-action: manipulation;
  }
  .large button { font-size: 17px; }
  button.fixed { background: var(--plan-stand); }
  button.lifted { transform: scale(1.3); z-index: 2; box-shadow: var(--shadow-pop); }
  i { position: absolute; right: -6px; top: -6px; font-style: normal; font-size: 11px; line-height: 14px; width: 14px; border-radius: 50%; background: var(--plan-stand); color: var(--plan-ink); border: 1px solid var(--pin-stroke); }
  button:focus-visible { outline: 3px solid var(--accent-ink); outline-offset: 2px; }
</style>
