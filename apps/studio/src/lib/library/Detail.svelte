<script lang="ts">
  // One photograph: larger, what its file says, where it came from and whether it arrived whole.
  import { api } from '../api.ts';
  import { count, exposureLine, formatBytes, heldOnly, keyOf, type LibraryRun, type PhotoDetail, type PhotoRow } from '../library.ts';
  import { plain } from '../errors.ts';
  import { UNCHECKED_TITLE, watchFindings, weaknesses, type ReadyFindings } from '../findings.ts';
  import { when } from '../stats.ts';
  import Icon from '../Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';
  import Camera from 'phosphor-svelte/lib/CameraIcon';
  import Aperture from 'phosphor-svelte/lib/ApertureIcon';
  import Sliders from 'phosphor-svelte/lib/FadersIcon';
  import Ruler from 'phosphor-svelte/lib/FrameCornersIcon';
  import Stack from 'phosphor-svelte/lib/StackIcon';
  import Clock from 'phosphor-svelte/lib/ClockIcon';
  import Eye from 'phosphor-svelte/lib/EyeIcon';
  import Left from 'phosphor-svelte/lib/CaretLeftIcon';
  import Right from 'phosphor-svelte/lib/CaretRightIcon';
  import Prohibit from 'phosphor-svelte/lib/ProhibitIcon';
  import Undo from 'phosphor-svelte/lib/ArrowUUpLeftIcon';

  let {
    project,
    row,
    runs,
    position,
    total,
    onstep,
    onflag,
    oninclude
  }: { project: string; row: PhotoRow; runs: LibraryRun[]; position: number; total: number; onstep: (by: number) => void; onflag: (rejected: boolean) => void; oninclude: () => void } = $props();

  let detail = $state.raw<PhotoDetail | null>(null);
  let image = $state('');
  let error = $state('');
  const key = $derived(keyOf(row));

  $effect(() => {
    const [run, photo] = [key.slice(0, key.indexOf('/')), key.slice(key.indexOf('/') + 1)];
    const ctl = new AbortController();
    detail = null;
    error = '';
    api.photo(project, run, photo, ctl.signal).then((d) => (detail = d), (e) => !ctl.signal.aborted && (error = plain(e)));
    return () => ctl.abort();
  });
  // Once for the project, not for each photograph. Without a full pass, or where the analysis
  // fails, the pane says nothing of findings; the report says why.
  let found = $state.raw<ReadyFindings | null>(null);
  $effect(() => {
    const id = project;
    const ctl = new AbortController();
    found = null;
    watchFindings(() => api.findings(id, ctl.signal), (f) => f.state === 'ready' && (found = f), ctl.signal).catch(() => undefined);
    return () => ctl.abort();
  });
  const weak = $derived(found ? weaknesses(found, row.run_id, row.photo_id, row.placed === false) : []);
  // The address alone, so a flag change does not fetch the picture again.
  const src = $derived(row.thumb_large);
  $effect(() => {
    const ctl = new AbortController();
    let url = '';
    image = '';
    api.thumbAt(src, ctl.signal).then(
      (b) => !ctl.signal.aborted && (image = url = URL.createObjectURL(b)),
      () => undefined
    );
    return () => {
      ctl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  });

  const info = $derived(detail?.info);
  const run = $derived(runs.find((r) => r.run_id === row.run_id));
  const camera = $derived(info?.camera ?? null);
  const exposure = $derived(info ? exposureLine(info) : '');
  const size = $derived(
    [row.width && `${row.width} × ${row.height}`, info?.megapixels && `${info.megapixels} MP`, formatBytes(row.bytes), info?.format ?? (row.raw ? 'RAW' : '')]
      .filter(Boolean)
      .join(' · ')
  );
  const WORDS: Record<string, string> = { image: 'Image', depth: 'Depth', confidence: 'Confidence' };
  const tone = (s: string) => (s === 'verified' || s === 'duplicate' ? 'ok' : s === 'unverified' || s === 'omitted' || s === 'dropped' ? 'warn' : 'err');
  const PREVIEW: Record<string, string> = { placed: 'Placed by the preview', confirmed: 'Confirmed by the preview', held: 'Held by the preview' };
</script>

<div class="detail">
  <div class="nav">
    <button type="button" class="iconbtn" aria-label="Previous photograph" title="Previous (left arrow)" disabled={position <= 0} onclick={() => onstep(-1)}><Icon of={Left} /></button>
    <span class="mono faint">{count(position + 1)} of {count(total)}</span>
    <button type="button" class="iconbtn" aria-label="Next photograph" title="Next (right arrow)" disabled={position >= total - 1} onclick={() => onstep(1)}><Icon of={Right} /></button>
  </div>
  <div class={['photo', row.flag === 'rejected' && 'rejected', !!row.turn && 'turned']} style:--turn="{row.turn ?? 0}deg">
    {#if image}<img src={image} alt={row.name} />{:else}<span class="faint">Loading…</span>{/if}
  </div>
  <h3>{row.name}</h3>
  {#if row.attention}<p class={['note', 'why', heldOnly(row) ? 'warn' : 'err']}><Icon of={Warning} on /><span>{row.attention}</span></p>{/if}
  {#if row.placed === false}<p class="note warn">Not placed by the full pass{row.said ? `: ${row.said}` : ''}</p>{/if}
  {#each weak.filter((w) => w.checked || !w.measured) as w (w.id)}<p class="note warn">{w.text}{w.measured ? '' : ' (possible cause, not measured)'}</p>{/each}
  {#if weak.some((w) => w.measured && !w.checked)}
    <details class="note">
      <summary>{UNCHECKED_TITLE}</summary>
      {#each weak.filter((w) => w.measured && !w.checked) as w (w.id)}<p>{w.text}</p>{/each}
    </details>
  {/if}
  {#if row.relaxed}<p class="note warn">Placed with relaxed thresholds; its position is less certain.</p>{/if}
  {#if error}<p class="note err">{error}</p>{/if}
  {#if row.left_out && row.flag !== 'rejected'}
    <button type="button" class="btn" onclick={oninclude} title="Takes it into the next full pass"><Icon of={Undo} />Include</button>
  {/if}
  <button type="button" class="btn" onclick={() => onflag(row.flag !== 'rejected')}>
    <Icon of={row.flag === 'rejected' ? Undo : Prohibit} />{row.flag === 'rejected' ? 'Restore' : 'Reject'}
  </button>
  <ul class="facts">
    {#if camera}<li title="Camera"><Icon of={Camera} /><span>{camera}</span></li>{/if}
    {#if info?.lens}<li title="Lens"><Icon of={Aperture} /><span>{info.lens}</span></li>{/if}
    {#if exposure}<li title="Exposure"><Icon of={Sliders} /><span>{exposure}</span></li>{/if}
    <li title="Size"><Icon of={Ruler} /><span>{size}</span></li>
    {#if row.taken}<li title="Taken"><Icon of={Clock} /><span>{when(row.taken)}</span></li>{/if}
    <li title="Run"><Icon of={Stack} /><span>{run?.label ?? row.run_id}</span></li>
    <!-- A held photograph is already said above, with its reason. -->
    {#if detail?.preview?.state && !(detail.preview.state === 'held' && heldOnly(row))}
      <li title="Preview" class={[detail.preview.state === 'held' && 'warn']}>
        <Icon of={Eye} /><span>{PREVIEW[detail.preview.state]}{detail.preview.reason ? `: ${detail.preview.reason}` : ''}</span>
      </li>
    {/if}
  </ul>
  {#if detail?.inventory?.length}
    <ul class="files" aria-label="Files">
      {#each detail.inventory as f (f.role)}
        <li class={tone(f.status)}><span class="dot"></span><span class="role">{WORDS[f.role] ?? f.role}</span><span>{f.status}</span></li>
      {/each}
    </ul>
  {/if}
</div>

<style>
  details summary { cursor: pointer; }
  .detail { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); align-content: start; }
  .nav { display: flex; justify-content: space-between; align-items: center; }
  .nav button:disabled { opacity: .4; cursor: default; }
  .photo { display: grid; place-items: center; min-height: 160px; background: var(--bg-field); border-radius: var(--r-2); overflow: hidden; }
  .photo img { display: block; width: 100%; max-height: 46dvh; object-fit: contain; }
  /* A square box, so that a quarter turn stays inside it. */
  .photo.turned { position: relative; width: min(100%, 46dvh); aspect-ratio: 1; align-self: center; margin-inline: auto; }
  .photo.turned img { position: absolute; inset: 0; width: 100%; height: 100%; max-height: none; transform: rotate(var(--turn)); }
  .photo.rejected img { opacity: .4; filter: grayscale(1); }
  h3 { font-size: var(--fs-md); overflow-wrap: anywhere; }
  .why { display: flex; gap: var(--sp-2); align-items: center; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); }
  .facts li { display: grid; grid-template-columns: 16px minmax(0, 1fr); gap: var(--sp-2); color: var(--text); overflow-wrap: anywhere; }
  .facts li :global(.ic) { color: var(--text-faint); margin-top: 1px; }
  .facts li.warn { color: var(--warn-ink); }
  .files { border-top: 1px solid var(--border); padding-top: var(--sp-3); }
  .files li { display: grid; grid-template-columns: 8px 90px minmax(0, 1fr); gap: var(--sp-2); align-items: center; }
  .files .role { color: var(--text-dim); }
  .ok { color: var(--truth-ink); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
</style>
