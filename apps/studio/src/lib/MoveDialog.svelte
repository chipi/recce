<script lang="ts">
  // One move, from picking the folder to what was left: the check, the confirmation, the
  // progress, and Resume or Discard after an interruption (ADR-0004).
  import { onMount } from 'svelte';
  import { api, type LocationKind, type Move, type MoveCheck, type Target } from './api.ts';
  import { reason } from './catalogs.ts';
  import { loadCatalogs } from './catalogs.svelte.ts';
  import { pollEvery, abandonedText, canAbandon, canCancel, canDiscard, canResume, checkText, fileName, isOver, kindLabel, missingText, phaseText, progressShare, progressText, stuck, timeLeft, type StuckMove } from './storage.ts';
  import FolderPicker from './FolderPicker.svelte';
  import Icon from './Icon.svelte';
  import Banner from './ui/Banner.svelte';
  import ArrowRight from 'phosphor-svelte/lib/ArrowRightIcon';

  let {
    catalog,
    kind,
    current,
    backInside = false,
    existing = null,
    onclose
  }: {
    catalog: { id: string; name: string };
    kind: LocationKind;
    current: string;
    /** The kind is in a folder of its own: it may go back inside the projects. */
    backInside?: boolean;
    existing?: Move | null;
    onclose: () => void;
  } = $props();

  // svelte-ignore state_referenced_locally
  let move = $state<StuckMove | null>(existing);
  let typed = $state('');
  let typedFile = $state('');
  let removed = $state('');
  let target = $state<{ to: Target | null; shown: string } | null>(null);
  let check = $state<MoveCheck | null>(null);
  let error = $state('');
  let busy = $state(false);

  const over = $derived(!!move && isOver(move));
  // A part file no move wrote stands in the way, of a move or of its check.
  const leftover = $derived.by(() => {
    const found = move ? (over ? null : move.leftover) : (check as (MoveCheck & { leftover?: string | null }) | null)?.leftover;
    return found && found !== removed && !move?.running ? found : null;
  });

  const removeLeftover = () =>
    run(async () => {
      const path = leftover!;
      await stuck.removeLeftover(catalog.id, path, typedFile);
      removed = path;
      typedFile = '';
      if (!move && target) check = await api.checkMove(catalog.id, kind, target.to);
    });
  const abandon = (disk: string) =>
    run(async () => {
      move = await stuck.abandon(move!.id, typed, disk);
      typed = '';
      await loadCatalogs();
    });

  async function run(work: () => Promise<void>) {
    busy = true;
    error = '';
    try {
      await work();
    } catch (e) {
      error = reason(e);
    } finally {
      busy = false;
    }
  }
  const pick = (to: Target | null, shown: string) =>
    run(async () => {
      target = { to, shown };
      check = null;
      check = await api.checkMove(catalog.id, kind, to);
    });
  const start = () =>
    run(async () => {
      move = await api.startMove(catalog.id, kind, target!.to);
      await loadCatalogs();
    });
  const act = (what: (id: string) => Promise<Move>) =>
    run(async () => {
      move = await what(move!.id);
      await loadCatalogs();
    });

  onMount(() => {
    let turn = 0;
    const timer = setInterval(async () => {
      const every = move && pollEvery(move);
      if (!move || !every || busy || ++turn % every) return;
      const ran = move.running;
      try {
        move = await api.move(move.id);
        if (ran && !move.running) await loadCatalogs();
      } catch (e) {
        error = reason(e);
      }
    }, 700);
    return () => clearInterval(timer);
  });
</script>

<dialog {@attach (d: HTMLDialogElement) => d.showModal()} {onclose} aria-labelledby="move-title">
  <div class="body">
    <h3 id="move-title">Move {kind === 'catalog' ? 'the catalog' : kindLabel(kind).toLowerCase()} of “{catalog.name}”</h3>

    {#if move}
      <p class="mono path">{move.source} <Icon of={ArrowRight} /> {move.target}</p>
      <p role="status"><b>{phaseText(move)}</b></p>
      {#if !over && !move.running}
        <!-- A journal keeps no count of what was copied: none is shown. -->
        <p class="note">{move.files_total.toLocaleString('en-US')} files in this move. Resume checks what is there and goes on.</p>
      {:else if !over}
        <progress max="1" value={progressShare(move)} aria-label="Progress"></progress>
        <p class="mono">{progressText(move)}</p>
        {#if move.current}<p class="mono path faint">{move.current}</p>{/if}
        {#if move.seconds_left !== null}<p class="note">{timeLeft(move.seconds_left)}</p>{/if}
        <p class="note">You can close this: the move goes on.</p>
      {/if}
      {#if move.error && !over}<Banner>{move.error}</Banner>{/if}
      {#if !over && !move.running && move.missing?.length}
        {#each move.missing as disk (disk)}
          <Banner tone="warn">{missingText(move, disk)}</Banner>
        {/each}
      {/if}
      {#if canAbandon(move)}
        <div class="giveup">
          <p><b>If that disk is gone for good</b>, give it up. The move is closed, and you can delete, import and capture in this catalog again.</p>
          <p>Nothing is deleted. Anything that was only on that disk is lost unless the disk returns. Old copies on other disks stay until you remove them.</p>
          {#if move.missing!.includes(move.target)}<p>The catalog will still look for its {kind === 'catalog' ? 'files' : kindLabel(kind).toLowerCase()} on that disk.</p>{/if}
          <label class="field">Type “{catalog.name}” to confirm<input class="input" autocomplete="off" bind:value={typed} /></label>
          {#each move.missing! as disk (disk)}
            <button class="btn danger" disabled={busy || typed !== catalog.name} onclick={() => abandon(disk)}>Give up on {disk}</button>
          {/each}
        </div>
      {/if}
      {#if move.abandoned}
        {#each abandonedText(move.abandoned) as line (line)}<p>{line}</p>{/each}
        {#if move.abandoned.only_there.count}
          <ul class="named">{#each move.abandoned.only_there.files as f (f)}<li class="mono">{f}</li>{/each}</ul>
        {/if}
        {#if move.abandoned.not_taken.count}
          <ul class="named">{#each move.abandoned.not_taken.files as f (f)}<li class="mono">{f}</li>{/each}</ul>
        {/if}
      {/if}
      {#if move.message}<p>{move.message[0].toUpperCase() + move.message.slice(1)}</p>{/if}
      {#if move.damaged.length}
        <p><b>Damaged, old copies kept</b></p>
        <ul class="named">{#each move.damaged as d (d)}<li class="mono">{d}</li>{/each}</ul>
      {/if}
      {#if move.kept.length && over}
        <p><b>Left where they were</b></p>
        <ul class="named">{#each move.kept as k (k.path)}<li><span class="mono">{k.path}</span> <span class="faint">{k.why}</span></li>{/each}</ul>
      {/if}
    {:else if target}
      <p class="mono path">{current} <Icon of={ArrowRight} /> {target.shown}</p>
      {#if check}
        {#if check.refused}<Banner tone="warn">{check.refused}</Banner>{:else}<p>{checkText(check, target.shown)}</p>{/if}
        {#if check.note}<Banner tone="info">{check.note}</Banner>{/if}
        {#if !check.refused}<p class="note">The catalog is closed while it moves. Every file is read back before the old copy is removed.</p>{/if}
      {:else if !error}
        <p class="note" role="status">Checking…</p>
      {/if}
    {:else}
      <p class="mono path">{current}</p>
      <FolderPicker onpick={pick} />
      {#if backInside}<button type="button" class="btn back" onclick={() => pick(null, 'inside each project')}>Put back inside each project</button>{/if}
    {/if}

    {#if leftover}
      <div class="giveup">
        <p>A left-over part file is in the way: <span class="mono path">{leftover}</span></p>
        <label class="field">Type “{fileName(leftover)}” to confirm<input class="input mono" autocomplete="off" bind:value={typedFile} /></label>
        <button class="btn danger" disabled={busy || typedFile !== fileName(leftover)} onclick={removeLeftover}>Remove this left-over file</button>
      </div>
    {/if}

    {#if error}<p class="err" role="alert">{error}</p>{/if}

    <div class="acts">
      {#if move && !over && !move.running}
        {#if canDiscard(move)}<button class="btn" disabled={busy} onclick={() => act(api.discardMove)}>Discard</button>{/if}
        {#if canResume(move)}<button class="btn primary" disabled={busy} onclick={() => act(api.resumeMove)}>Resume</button>{/if}
      {:else if move && canCancel(move)}
        <button class="btn" disabled={busy} onclick={() => act(api.cancelMove)}>Cancel the move</button>
      {/if}
      {#if !move && target}
        <button class="btn" onclick={() => ((target = null), (check = null), (error = ''))}>Another folder</button>
        <button class="btn primary" disabled={busy || !check || !!check.refused} onclick={start}>Move</button>
      {/if}
      <button class="btn" onclick={onclose}>{over ? 'Done' : 'Close'}</button>
    </div>
  </div>
</dialog>

<style>
  dialog { width: min(720px, calc(100vw - 32px)); max-height: calc(100vh - 32px); padding: var(--sp-4); background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog::backdrop { background: var(--scrim); }
  .body { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  h3 { font-size: var(--fs-lg); overflow-wrap: anywhere; }
  p { overflow-wrap: anywhere; }
  .path { color: var(--text-dim); }
  progress { width: 100%; height: 12px; accent-color: var(--accent-ink); }
  .named { margin: 0; padding-left: var(--sp-4); max-height: 10rem; overflow: auto; overflow-wrap: anywhere; }
  .btn { height: 36px; }
  .back { justify-self: start; }
  .giveup { display: grid; gap: var(--sp-2); padding: var(--sp-3); border: 1px solid var(--border-strong); border-radius: var(--r-2); overflow-wrap: anywhere; }
  .giveup .btn { justify-self: start; height: auto; min-height: 36px; white-space: normal; }
  .danger { color: var(--error-ink); }
  .acts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); }
</style>
