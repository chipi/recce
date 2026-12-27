<script lang="ts">
  // The timeline (RC-05 section 5): one cursor over the photographs in the order they arrived.
  // Live, it follows the capture; moved or played, the scene shows the walk up to the cursor.
  import { tick } from 'svelte';
  import type { Camera } from './api.ts';
  import { camKey, uprightTurn } from './model.ts';
  import { lazyThumb, type ThumbCache } from './thumbs.ts';
  import Icon from './Icon.svelte';
  import Play from 'phosphor-svelte/lib/PlayIcon';
  import Pause from 'phosphor-svelte/lib/PauseIcon';
  import Broadcast from 'phosphor-svelte/lib/BroadcastIcon';

  let {
    cams,
    fromPass = false,
    unplaced,
    cursor = $bindable(null),
    picked,
    thumbs,
    onpick,
    compact = false
  }: {
    cams: Camera[];
    /** The photographs are a full pass's, for a project with no live preview. */
    fromPass?: boolean;
    /** The photographs to mark as not placed; without it, those with no position. */
    unplaced?: Set<string>;
    cursor: number | null;
    picked: string | null;
    thumbs: ThumbCache;
    onpick: (key: string) => void;
    compact?: boolean;
  } = $props();

  let playing = $state(false);
  let strip = $state<HTMLElement>();
  let timer: ReturnType<typeof setInterval> | undefined;

  const total = $derived(cams.length);
  const at = $derived(cursor ?? total);
  const now = $derived(at > 0 ? cams[at - 1] : null);
  // Where a new run starts: a mark on the ruler.
  const runStarts = $derived(cams.flatMap((c, i) => (i > 0 && c.run_id !== cams[i - 1].run_id ? [i] : [])));

  function stop() {
    playing = false;
    clearInterval(timer);
  }
  function play() {
    if (playing) return stop();
    if (cursor === null || cursor >= total) cursor = 0;
    playing = true;
    // About 20 seconds for a whole walk, never slower than 8 photographs a second.
    const step = Math.max(1, Math.round(total / 160));
    timer = setInterval(() => {
      const next = (cursor ?? 0) + step;
      if (next >= total) {
        cursor = null;
        stop();
      } else cursor = next;
    }, 125);
  }
  function live() {
    stop();
    cursor = null;
  }
  function seek(e: Event) {
    stop();
    const v = Number((e.target as HTMLInputElement).value);
    cursor = v >= total ? null : v;
  }

  // Keep the photograph at the cursor in view.
  $effect(() => {
    void at;
    void tick().then(() => {
      const el = strip?.querySelector<HTMLElement>('.now');
      if (!el || !strip) return;
      const r = el.offsetLeft - strip.clientWidth / 2 + el.clientWidth / 2;
      strip.scrollTo({ left: r, behavior: playing || cursor === null ? 'auto' : 'smooth' });
    });
  });
  $effect(() => () => clearInterval(timer));
</script>

<div class={['time', compact && 'compact']}>
  <div class="transport">
    <button class="iconbtn" onclick={play} aria-label={playing ? 'Pause the replay' : 'Replay the walk'} title={playing ? 'Pause' : 'Replay the walk'} disabled={!total}>
      <Icon of={playing ? Pause : Play} on={playing} />
    </button>
    <button class="iconbtn" onclick={live} aria-pressed={cursor === null} title="Follow the capture">
      <Icon of={Broadcast} on={cursor === null} /><span>Live</span>
    </button>
    <span class="pos">
      {#if now}
        Photo <b class="mono">{at}</b> <span class="faint">of</span> <b class="mono">{total}</b>
        <span class="mono faint">{now.run_id} · {now.photo_id}</span>
      {:else}
        <span class="faint">No photographs yet</span>
      {/if}
    </span>
    {#if !compact}<span class="order faint">{fromPass ? "The full pass's photographs, by run" : 'In the order they arrived'}</span>{/if}
  </div>
  <div class="ruler">
    <div class="track"></div>
    <div class="fill" style:width="{total ? (at / total) * 100 : 0}%"></div>
    {#each runStarts as i (i)}<div class="mark" style:left="{(i / total) * 100}%" title="A new run starts"></div>{/each}
    <div class="head" style:left="calc({total ? (at / total) * 100 : 0}% - 1px)"></div>
    <input type="range" min="0" max={total} value={at} oninput={seek} aria-label="Timeline cursor" disabled={!total} />
  </div>
  <div class="strip scroll" bind:this={strip}>
    {#each cams as c, i (camKey(c))}
      <button
        class={['ph', uprightTurn(c) % 180 !== 0 && 'portrait', i < at && 'in', i === at - 1 && 'now', camKey(c) === picked && 'sel', (unplaced ? unplaced.has(camKey(c)) : !c.position) && 'unplaced']}
        {@attach lazyThumb(thumbs, c.run_id, c.photo_id, uprightTurn(c))}
        onclick={() => onpick(camKey(c))}
        aria-label="Photo {c.photo_id}, run {c.run_id}"
      >
        <span>{i + 1}</span>
      </button>
    {/each}
  </div>
</div>

<style>
  .time {
    height: 100%; display: grid; grid-template-rows: 40px 24px minmax(0, 1fr); padding: 0 var(--sp-4); min-width: 0;
    background: var(--bg-panel); border-top: 1px solid var(--border);
  }
  .transport { display: flex; align-items: center; gap: var(--sp-2); font-size: var(--fs-sm); min-width: 0; white-space: nowrap; }
  .transport .iconbtn:disabled { opacity: .5; cursor: default; }
  .pos { display: flex; gap: var(--sp-2); align-items: baseline; margin-left: var(--sp-2); min-width: 0; overflow: hidden; }
  .pos b { font-weight: 500; }
  .order { margin-left: auto; }
  .ruler { position: relative; }
  .ruler input { position: absolute; inset: 0; width: 100%; margin: 0; opacity: 0; cursor: pointer; z-index: 2; }
  .ruler .track { position: absolute; left: 0; right: 0; top: 10px; height: 4px; border-radius: 2px; background: var(--bg-field); }
  .ruler .fill { position: absolute; left: 0; top: 10px; height: 4px; border-radius: 2px; background: linear-gradient(90deg, var(--accent), var(--new)); }
  .ruler .head { position: absolute; top: 4px; width: 2px; height: 16px; background: var(--text); border-radius: 1px; }
  .ruler .mark {
    position: absolute; top: 0; width: 0; height: 0; transform: translateX(-5px);
    border-left: 5px solid transparent; border-right: 5px solid transparent; border-top: 7px solid var(--new);
  }
  .strip { display: flex; gap: var(--sp-1); overflow-x: auto; overflow-y: hidden; padding: var(--sp-3) 2px var(--sp-2); align-items: flex-start; }
  .ph {
    flex: 0 0 auto; width: 96px; height: 72px; padding: 0; border-radius: var(--r-1); cursor: pointer; position: relative;
    background: var(--bg-field) center/cover no-repeat; border: 1px solid var(--border); opacity: .28;
    transition: opacity var(--dur), transform var(--dur);
  }
  .ph.in { opacity: .9; }
  .ph.now { opacity: 1; outline: 2px solid var(--new); outline-offset: 1px; transform: translateY(-3px); }
  .ph.sel { opacity: 1; outline: 2px solid var(--accent); outline-offset: 1px; }
  .ph.unplaced { border-style: dashed; border-color: var(--warn-ink); }
  .ph span { position: absolute; left: var(--sp-1); bottom: 2px; font: var(--fs-xs) var(--mono); color: var(--on-photo); text-shadow: 0 1px 2px #000; }
  .compact { grid-template-rows: 36px minmax(0, 1fr); padding: 0 var(--sp-3); }
  .compact .ruler { display: none; }
  .compact .ph { width: 60px; height: 40px; }
  /* Held upright: the tile is upright too, the same height. */
  .ph.portrait { width: 54px; }
  .compact .ph.portrait { width: 30px; }
  .compact .strip { padding: var(--sp-1) 2px var(--sp-2); }
</style>
