<script lang="ts">
  // A job's state, progress bar and stages: the inspector's short form and the Jobs page's long one.
  import type { JobStage, JobState } from '../api.ts';
  import { saysAttempt } from '../workflows.ts';
  import { saysWaiting } from '../usage.ts';
  import { waitingFor } from '../pass.ts';
  import { waitsForNode } from '../runsOn.ts';
  import Icon from '../Icon.svelte';
  import ProductIcon from '../ProductIcon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import XCircle from 'phosphor-svelte/lib/XCircleIcon';
  import CircleDashed from 'phosphor-svelte/lib/CircleDashedIcon';
  import CircleNotch from 'phosphor-svelte/lib/CircleNotchIcon';
  import MinusCircle from 'phosphor-svelte/lib/MinusCircleIcon';
  import Hourglass from 'phosphor-svelte/lib/HourglassMediumIcon';

  let {
    state: jobState,
    progress,
    stages = [],
    error = null,
    warnings = [],
    oncancel,
    onautomatic
  }: { state: JobState; progress: number; stages?: JobStage[]; error?: string | null; warnings?: string[]; oncancel?: () => Promise<unknown>; onautomatic?: () => Promise<unknown> } = $props();
  // What a stage already says under itself is not said again below.
  const rest = $derived(warnings.filter((w) => !stages.some((s) => s.warning === w)));
  let cancelling = $state(false);
  let asking = $state(false);
  const icon = (s: string) =>
    s === 'done' ? CheckCircle : s === 'failed' ? XCircle : s === 'cancelled' ? MinusCircle : s === 'running' ? CircleNotch : s === 'waiting for a node' ? Hourglass : CircleDashed;
  async function cancel() {
    asking = false;
    cancelling = true;
    try {
      await oncancel?.();
    } finally {
      cancelling = false;
    }
  }
  // The engine names stages by their registry id; the person reads what they make.
  const STAGE_NAMES: Record<string, string> = { 'mesh/tsdf': 'Mesh from the depth maps', 'datasheet/full': 'Datasheet' };
</script>

<div class="job" aria-live="polite">
  <div class="line">
    <span class={['chip small', jobState === 'done' && 'ok', jobState === 'failed' && 'err']}>{jobState}</span>
    <span class="mono">{Math.round(progress * 100)}%</span>
  </div>
  <div class="bar"><i style:width="{progress * 100}%"></i></div>
  {#if stages.length}
    <ol class="stages">
      {#each stages as st (st.stage)}
        {const held = $derived(st.state === 'queued' && saysWaiting(st.reason))}
        <li class={st.state === 'waiting for a node' || held ? 'blocked' : st.state}>
          <span class={['ic', st.state === 'running' && 'spin']}><Icon of={held ? Hourglass : icon(st.state)} on={st.state === 'done' || st.state === 'failed'} /></span>
          <span class="made"><span class="ic"><ProductIcon name={st.stage} size={14} on={st.state === 'done'} /></span><span class="name">{STAGE_NAMES[st.stage] ?? st.stage}</span></span>
          <span class="mono faint">{st.state}{st.attempts > 1 && !saysAttempt(st.reason) ? `, try ${st.attempts}` : ''}</span>
          {#if st.reason && !st.blocked}<span class="why">{st.reason}</span>{/if}
          {#if st.condition}<span class="why">{st.condition}</span>{/if}
          {#if st.assigned_because}<span class="why">Node chosen: {st.assigned_because}</span>{/if}
          {#if st.error && jobState === 'done'}<span class="why warned">{st.error}</span>{/if}
          {#if st.warning}<span class="why warned">{st.warning}</span>{/if}
        </li>
      {/each}
    </ol>
  {/if}
  {#if jobState === 'queued' || jobState === 'running'}
    {#each waitingFor(stages) as w (w)}<p class="note warned">{w}</p>{/each}
  {/if}
  {#if onautomatic && (jobState === 'queued' || jobState === 'running') && waitsForNode(stages)}
    <button class="btn small stop" type="button" onclick={() => onautomatic()}>Continue on Automatic</button>
  {/if}
  {#each rest as w, i (i)}<p class="note warned">{w}</p>{/each}
  {#if error}<p class={['note', jobState !== 'cancelled' && 'err']}>{error}</p>{/if}
  {#if oncancel && (jobState === 'queued' || jobState === 'running')}
    {#if asking}
      <p class="note">Cancel this job? The stage it is in is lost.</p>
      <button class="btn small stop" type="button" onclick={() => (asking = false)}>Keep it running</button>
      <button class="btn small stop" type="button" onclick={(e) => e.detail < 2 && cancel()}>Cancel it</button>
    {:else}
      <button class="btn small stop" type="button" onclick={() => (asking = true)} disabled={cancelling}>{cancelling ? 'Cancelling' : 'Cancel the job'}</button>
    {/if}
  {/if}
</div>

<style>
  .job { display: grid; gap: var(--sp-2); }
  .line { display: flex; justify-content: space-between; align-items: center; }
  .bar { height: 4px; border-radius: 2px; background: var(--bg-field); overflow: hidden; }
  .bar i { display: block; height: 100%; background: linear-gradient(90deg, var(--accent), var(--new)); transition: width var(--dur); }
  .stages { list-style: none; margin: var(--sp-1) 0 0; padding: 0; display: grid; gap: var(--sp-1); font-size: var(--fs-sm); }
  .stages li { display: grid; grid-template-columns: 18px minmax(0, 1fr) auto; gap: var(--sp-2); align-items: center; color: var(--text-dim); }
  .stages li.done .ic { color: var(--truth-ink); }
  .stages li.failed .ic { color: var(--error-ink); }
  .stages li.running { color: var(--text); }
  .stages li.running .ic { color: var(--accent-ink); }
  .stages li.blocked .ic { color: var(--warn-ink); }
  .why { grid-column: 2 / -1; overflow-wrap: anywhere; }
  .warned { color: var(--warn-ink); overflow-wrap: anywhere; }
  .ic { display: inline-flex; }
  .made { display: flex; align-items: center; gap: var(--sp-1); min-width: 0; }
  .name { min-width: 0; overflow-wrap: anywhere; }
  .stop { justify-self: start; }
  .spin { animation: spin 1.2s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>
