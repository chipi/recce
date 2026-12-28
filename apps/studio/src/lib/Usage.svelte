<script lang="ts">
  // Each member's wall time by month and stage, over the last twelve months.
  import { onMount } from 'svelte';
  import { formatBytes } from './catalogs.ts';
  import { byMember, durationWords, monthWords, type MemberUse } from './usage.ts';
  import { usageApi } from './usageApi.ts';
  import ProductIcon from './ProductIcon.svelte';

  let { server }: { server: string } = $props();

  let members = $state<MemberUse[] | null>(null);
  let failed = $state('');

  onMount(async () => {
    const now = new Date();
    const from = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 11, 1)).toISOString().slice(0, 10);
    try {
      members = byMember((await usageApi.usage(server, 'month,stage', from)).rows);
    } catch (e) {
      failed = (e as Error).message;
    }
  });
</script>

<div class="usage">
  {#if failed}<p class="note err" role="alert">{failed}</p>
  {:else if members && !members.length}<p class="note">Nothing has run yet.</p>
  {/if}
  {#each members ?? [] as m (m.id)}
    <section aria-label="Usage of {m.name}">
      <h4>{m.name} <span class="note">{durationWords(m.wall_s)}</span></h4>
      <div class="chart" role="img" aria-label={m.months.map((x) => `${monthWords(x.month)}: ${durationWords(x.wall_s)}`).join(', ')}>
        {#each m.months as month (month.month)}
          <span class="note">{monthWords(month.month)}</span>
          <span class="track"><i style:width="{month.share * 100}%"></i></span>
          <span class="mono">{durationWords(month.wall_s)}</span>
        {/each}
      </div>
      <table>
        <thead><tr><th>Stage</th><th>Time</th><th>Tasks</th><th>In</th><th>Out</th></tr></thead>
        {#each m.months as month (month.month)}
          <tbody>
            <tr><th colspan="5" scope="rowgroup">{monthWords(month.month)}</th></tr>
            {#each month.stages as s (s.stage)}
              <tr>
                <td class="mono stage">{#if s.stage}<span class="of"><ProductIcon name={s.stage} size={14} /></span>{/if}{s.stage}</td><td>{durationWords(s.wall_s)}</td><td>{s.attempts}</td>
                <td>{formatBytes(s.input_bytes)}</td><td>{formatBytes(s.output_bytes)}</td>
              </tr>
            {/each}
          </tbody>
        {/each}
      </table>
    </section>
  {/each}
</div>

<style>
  .usage { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); min-width: 0; }
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-2); min-width: 0; border-top: 1px solid var(--border); padding-top: var(--sp-3); }
  h4 { margin: 0; font-size: var(--fs-md); overflow-wrap: anywhere; }
  .chart { display: grid; grid-template-columns: auto minmax(40px, 1fr) auto; gap: var(--sp-1) var(--sp-2); align-items: center; max-width: 36rem; }
  .track { height: 8px; border-radius: 2px; background: var(--bg-field); overflow: hidden; }
  .track i { display: block; height: 100%; min-width: 2px; background: var(--accent); }
  table { width: 100%; max-width: 48rem; border-collapse: collapse; font-size: var(--fs-sm); font-variant-numeric: tabular-nums; }
  th, td { padding: 3px 4px; border-bottom: 1px solid var(--border); text-align: right; }
  th:first-child, td:first-child { text-align: left; }
  thead th { color: var(--text-dim); font-weight: 500; }
  .stage { overflow-wrap: anywhere; }
  .of { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); font-weight: 400; }
  .err { color: var(--error-ink); }
</style>
