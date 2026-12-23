<script lang="ts">
  // A gap as a field shot card (RC-05 section 7.4): number, kind and priority, then Stand, Shoot,
  // Why and Seen, then what to do with it.
  import type { Camera, Gap } from './api';
  import { GAP_KINDS, gapColour } from './scene';
  import { lazyThumb, type ThumbCache } from './thumbs';
  import Ring from './Ring.svelte';
  import Icon from './Icon.svelte';
  import Crosshair from 'phosphor-svelte/lib/CrosshairIcon';
  import ImageIcon from 'phosphor-svelte/lib/ImageIcon';

  let {
    gap,
    n,
    selected,
    stand,
    thumbs,
    onselect,
    onshow,
    onstand,
    showRun = false
  }: {
    gap: Gap;
    n: number;
    selected: boolean;
    stand: { cam: Camera; distance: number } | null;
    thumbs: ThumbCache;
    onselect: () => void;
    onshow: () => void;
    onstand: (cam: Camera) => void;
    showRun?: boolean;
  } = $props();

  const level = $derived(gap.severity?.level ?? 'info');
  const high = $derived(level === 'major' || level === 'critical');
  const ring = $derived(gap.evidence?.ring);
  const sides = $derived(ring ? ring.seen.filter((s) => s > 0).length : 0);
  const kindLabel = $derived(GAP_KINDS[gap.kind]?.label ?? gap.kind.replaceAll('_', ' '));
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<article class={['card', selected && 'sel']} style:--kind={gapColour(gap.kind)} onclick={onselect} aria-label="Gap {n}: {gap.text?.title ?? kindLabel}">
  <header>
    <span class="num">{n}</span>
    <span class="kind">{gap.kind.replaceAll('_', ' ')}</span>
    <span class={['sev', !high && 'low']}>{level}</span>
  </header>
  <h3>{gap.text?.title ?? kindLabel}</h3>
  <ul class="facts">
    {#if stand || gap.text?.where}
      <li class="stand">
        <i>Stand</i>
        <span>
          {#if stand}
            <button
              class="thumb"
              {@attach lazyThumb(thumbs, stand.cam.run_id, stand.cam.photo_id)}
              onclick={(e) => {
                e.stopPropagation();
                onstand(stand.cam);
              }}
              aria-label="Show photo {stand.cam.photo_id}"
            ></button>
          {/if}
          <span>
            {#if stand && !gap.text?.where?.includes(stand.cam.photo_id)}<b>{stand.cam.photo_id}</b>{/if}
            {#if gap.text?.where}<span class="dim">{gap.text.where}</span>{:else if stand}<span class="dim">{stand.distance.toFixed(1)} m from the gap</span>{/if}
          </span>
        </span>
      </li>
    {/if}
    {#if gap.text?.instruction}<li><i>Shoot</i><span>{gap.text.instruction}</span></li>{/if}
    {#if gap.text?.why}<li><i>Why</i><span class="dim">{gap.text.why}</span></li>{/if}
    {#if ring}
      <li>
        <i>Seen</i>
        <span class="cover">
          <Ring seen={ring.seen} size={56} />
          <span class="dim">{sides === 0 ? 'No photograph saw it yet.' : `Seen from ${sides} of ${ring.seen.length} directions.`}</span>
        </span>
      </li>
    {/if}
  </ul>
  <div class="acts">
    <button
      class={['chipbtn', selected && 'on']}
      onclick={(e) => {
        e.stopPropagation();
        onshow();
      }}
    >
      <Icon of={Crosshair} size={14} on={selected} />Show in 3D
    </button>
    {#if stand}
      <button
        class="chipbtn"
        onclick={(e) => {
          e.stopPropagation();
          onstand(stand.cam);
        }}
      >
        <Icon of={ImageIcon} size={14} />Nearest photo
      </button>
    {/if}
    {#if showRun && (gap.found_in_run ?? gap.run_id)}<span class="found mono faint">found in {gap.found_in_run ?? gap.run_id}</span>{/if}
  </div>
</article>

<style>
  .card {
    border: 1px solid var(--border); border-radius: var(--r-3); padding: var(--sp-4); background: var(--bg-raised);
    cursor: pointer; transition: border-color var(--dur-fast); display: grid; gap: var(--sp-3);
  }
  .card:hover { border-color: var(--border-strong); }
  .card.sel { border-color: var(--kind); box-shadow: inset 3px 0 0 var(--kind); }
  header { display: flex; align-items: center; gap: var(--sp-3); }
  .num {
    width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center; flex: none;
    background: var(--kind); color: var(--on-fill); font: 600 var(--fs-lg) var(--mono);
  }
  .kind { font: 500 var(--fs-sm) var(--mono); text-transform: uppercase; letter-spacing: .04em; color: var(--text); }
  .sev {
    margin-left: auto; font: 500 var(--fs-xs) var(--mono); text-transform: uppercase; letter-spacing: .04em;
    padding: 0 var(--sp-2); line-height: 20px; border-radius: var(--r-1); border: 1px solid var(--new-ink); color: var(--new-ink);
  }
  .sev.low { border-color: var(--border-strong); color: var(--text-dim); }
  h3 { font-size: var(--fs-lg); font-weight: 600; line-height: 1.35; }
  .facts { list-style: none; padding: 0; margin: 0; display: grid; border-top: 1px solid var(--border); }
  .facts li {
    display: grid; grid-template-columns: 48px minmax(0, 1fr); gap: var(--sp-3); padding: var(--sp-2) 0;
    border-bottom: 1px solid var(--border); font-size: var(--fs-sm); line-height: 1.45;
  }
  .facts li > i {
    font: 500 var(--fs-xs) var(--mono); font-style: normal; color: var(--text-dim); text-transform: uppercase;
    letter-spacing: .05em; padding-top: 2px;
  }
  .stand > span { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: var(--sp-3); align-items: center; }
  .stand > span > span { display: grid; gap: 2px; min-width: 0; }
  .stand b { font: 500 var(--fs-sm) var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .thumb {
    width: 72px; aspect-ratio: 4/3; border-radius: var(--r-1); padding: 0; cursor: zoom-in;
    background: var(--bg-field) center/cover no-repeat; border: 1px solid var(--border);
  }
  .cover { display: flex; align-items: center; gap: var(--sp-3); }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2); }
  .found { margin-left: auto; font-size: var(--fs-xs); }
</style>
