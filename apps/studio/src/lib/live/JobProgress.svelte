<script lang="ts">
  // A job's state, progress bar and stages: the inspector's short form and the Jobs page's long one.
  import type { JobStage, JobState } from '../api.ts';
  import Icon from '../Icon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import XCircle from 'phosphor-svelte/lib/XCircleIcon';
  import CircleDashed from 'phosphor-svelte/lib/CircleDashedIcon';
  import CircleNotch from 'phosphor-svelte/lib/CircleNotchIcon';

  let { state, progress, stages = [], error = null }: { state: JobState; progress: number; stages?: JobStage[]; error?: string | null } = $props();
  const icon = (s: string) => (s === 'done' ? CheckCircle : s === 'failed' ? XCircle : s === 'running' ? CircleNotch : CircleDashed);
  // The engine names stages by their registry id; the person reads what they make.
  const STAGE_NAMES: Record<string, string> = { 'mesh/tsdf': 'Mesh from the depth maps', 'datasheet/full': 'Datasheet' };
</script>

<div class="job" aria-live="polite">
  <div class="line">
    <span class={['chip small', state === 'done' && 'ok', state === 'failed' && 'err']}>{state}</span>
    <span class="mono">{Math.round(progress * 100)}%</span>
  </div>
  <div class="bar"><i style:width="{progress * 100}%"></i></div>
  {#if stages.length}
    <ol class="stages">
      {#each stages as st (st.stage)}
        <li class={st.state}>
          <span class={['ic', st.state === 'running' && 'spin']}><Icon of={icon(st.state)} on={st.state === 'done' || st.state === 'failed'} /></span>
          <span>{STAGE_NAMES[st.stage] ?? st.stage}</span>
          <span class="mono faint">{st.state}{st.attempts > 1 ? `, try ${st.attempts}` : ''}</span>
        </li>
      {/each}
    </ol>
  {/if}
  {#if error}<p class="note err">{error}</p>{/if}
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
  .ic { display: inline-flex; }
  .spin { animation: spin 1.2s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>
