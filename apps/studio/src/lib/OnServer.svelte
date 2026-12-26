<script lang="ts">
  // What one server holds for this Studio's member, and deleting it. The owner of the server also
  // sees each member's totals and may delete their data by job, without their names.
  import { onMount } from 'svelte';
  import { careApi } from './careApi.ts';
  import { formatBytes } from './catalogs.ts';
  import { NO_FILTER, confirmWords, deletionWords, filtered, projectChoices, projectWords, removedWords, type Holdings, type JobFilter, type Removal, type Removed } from './care.ts';
  import Dialog from './ui/Dialog.svelte';

  let { server, label }: { server: string; label: string } = $props();

  let held = $state<Holdings | null>(null);
  let member = $state('');
  let filter = $state<JobFilter>({ ...NO_FILTER });
  let chosen = $state<string[]>([]);
  let chosenShares = $state<string[]>([]);
  let days = $state(30);
  let asked = $state<{ removal: Removal; would: Removed } | null>(null);
  let typed = $state('');
  let result = $state('');
  let failed = $state('');
  let busy = $state(false);

  const rows = $derived(held ? filtered(held.jobs, filter) : []);
  const projects = $derived(held ? projectChoices(held.jobs) : []);
  const gone = $derived(held?.jobs.filter((j) => j.project?.state === 'gone').map((j) => j.job_id) ?? []);

  async function load() {
    try {
      held = await careApi.holdings(server, member || undefined);
      failed = '';
    } catch (e) {
      failed = (e as Error).message;
    }
  }
  onMount(() => void load());

  function look(id: string) {
    member = id;
    chosen = [];
    chosenShares = [];
    filter = { ...NO_FILTER };
    held = null;
    void load();
  }
  /** Nothing is deleted before the server has said what would go. */
  async function ask(what: Omit<Removal, 'dry_run' | 'member_id'>) {
    busy = true;
    failed = result = typed = '';
    const removal: Removal = { ...what, ...(member ? { member_id: member } : {}), dry_run: true };
    try {
      asked = { removal, would: await careApi.remove(server, removal) };
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  async function remove() {
    if (!asked) return;
    busy = true;
    failed = '';
    try {
      const done = await careApi.remove(server, { ...asked.removal, dry_run: false, ...(asked.removal.everything ? { confirm: typed.trim() } : {}) });
      result = removedWords(done);
      asked = null;
      chosen = [];
      chosenShares = [];
      await load();
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  const all = (on: boolean) => (chosen = on ? rows.map((j) => j.job_id) : []);
  const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString() : '');
</script>

<div class="held">
  {#if held}
    <p class="totals">
      <b>{formatBytes(held.bytes)}</b> {member ? 'held for this member' : 'held for you'} · {held.jobs.length} jobs · {held.shares.length} share links · {held.uploads.count} unused uploads ({formatBytes(held.uploads.bytes)}) · server disk {formatBytes(held.disk_free_bytes)} free
    </p>
    <p class="note">Deleting here removes the server's copy. Your projects and their results in the catalog stay.</p>

    {#if held.members && held.members.length > 1}
      <div class="bar">
        <label class="field">Whose
          <select class="input" value={member} onchange={(e) => look(e.currentTarget.value)}>
            <option value="">Mine</option>
            {#each held.members as m (m.member_id)}<option value={m.member_id}>{m.name}: {m.jobs} jobs, {m.shares} links, {formatBytes(m.bytes)}</option>{/each}
          </select>
        </label>
      </div>
    {/if}

    <div class="bar">
      {#if !member}
        <label class="field">Project
          <select class="input" bind:value={filter.project} onchange={() => (chosen = [])}>
            <option value="">All</option>
            {#each projects as p (p.id)}<option value={p.id}>{p.label}</option>{/each}
          </select>
        </label>
      {/if}
      <label class="field">State
        <select class="input" bind:value={filter.state} onchange={() => (chosen = [])}>
          <option value="">All</option>
          <option value="finished">Finished</option>
          <option value="unfinished">Running or waiting</option>
          <option value="failed">Failed</option>
        </select>
      </label>
      <label class="field">Ended more than, days ago<input class="input num" type="number" min="0" bind:value={filter.olderThanDays} oninput={() => (chosen = [])} /></label>
    </div>

    {#if rows.length}
      <div class="table">
        <table>
          <thead><tr><th><input type="checkbox" aria-label="Choose every job shown" checked={chosen.length === rows.length} onchange={(e) => all(e.currentTarget.checked)} /></th><th>Job</th><th>State</th><th>Ended</th><th>Sent</th><th>Made</th></tr></thead>
          <tbody>
            {#each rows as j (j.job_id)}
              <tr>
                <td><input type="checkbox" aria-label={`Choose ${j.job_id}`} value={j.job_id} bind:group={chosen} /></td>
                <td>{projectWords(j)}{#if j.project}<span class="mono faint">{j.job_id}</span>{/if}</td>
                <td>{j.state}</td><td>{day(j.ended_at)}</td><td>{formatBytes(j.input_bytes)}</td><td>{formatBytes(j.output_bytes)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else}
      <p class="note">{held.jobs.length ? 'No job matches.' : 'No job is held.'}</p>
    {/if}

    {#if held.shares.length}
      <ul>
        {#each held.shares as s (s.handle)}
          <li><label><input type="checkbox" value={s.handle} bind:group={chosenShares} />Share link{s.project ? ` of ${s.project.name}` : ''}, {day(s.created_at)} · {formatBytes(s.bytes)} · {s.views} views{s.reach ? ` · opens ${s.reach === 'public' ? 'for anyone' : s.reach === 'network' ? 'on the network' : 'on the server only'}` : ''}</label></li>
        {/each}
      </ul>
    {/if}

    <div class="bar">
      <button class="btn danger" disabled={busy || (!chosen.length && !chosenShares.length)} onclick={() => ask({ jobs: chosen, shares: chosenShares })}>Delete chosen…</button>
      {#if gone.length}<button class="btn" disabled={busy} onclick={() => ask({ jobs: gone })}>Delete jobs of gone projects…</button>{/if}
      <label class="field">Finished more than, days ago<input class="input num" type="number" min="0" bind:value={days} /></label>
      <button class="btn" disabled={busy} onclick={() => ask({ older_than_days: days })}>Delete those…</button>
      {#if held.uploads.count}<button class="btn" disabled={busy} onclick={() => ask({ uploads: true })}>Delete unused uploads…</button>{/if}
      <button class="btn danger" disabled={busy} onclick={() => ask({ everything: true })}>Delete everything {member ? 'of this member' : 'of mine'}…</button>
    </div>

    {#if result}<p class="note" role="status">{result}</p>{/if}
    {#if held.deletions.length}
      <details>
        <summary>What was deleted lately</summary>
        <ul>{#each held.deletions as d, i (i)}<li class="note">{deletionWords(d)}</li>{/each}</ul>
      </details>
    {/if}
  {:else if !failed}
    <p class="note">Asking the server…</p>
  {/if}
  {#if failed && !asked}<p class="err" role="alert">{failed}</p>{/if}
</div>

{#if asked}
  <Dialog title={asked.removal.everything ? `Delete everything on ${label}?` : `Delete from ${label}?`} onclose={() => (asked = null)}>
    <p class="note">{confirmWords(asked.would)}</p>
    {#if asked.removal.uploads && !asked.removal.everything}<p class="note">An upload still going on is removed too and has to be sent again.</p>{/if}
    <form onsubmit={(e) => (e.preventDefault(), void remove())}>
      {#if asked.removal.everything}
        <p class="note">This covers everything this server holds under your login, from every Studio that uses it.</p>
        <label class="field"><span>Type <b>{label}</b> to confirm</span><input class="input" bind:value={typed} autocomplete="off" /></label>
      {/if}
      {#if failed}<p class="err" role="alert">{failed}</p>{/if}
      <div class="acts">
        <button class="btn" type="button" onclick={() => (asked = null)}>Cancel</button>
        <button class="btn danger" type="submit" disabled={busy || (!!asked.removal.everything && typed.trim() !== label) || !(asked.would.jobs || asked.would.shares || asked.would.uploads)}>Delete</button>
      </div>
    </form>
  </Dialog>
{/if}

<style>
  .held { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); min-width: 0; }
  .bar { display: flex; flex-wrap: wrap; align-items: end; gap: var(--sp-2); }
  .btn, .input { height: 36px; }
  .num { width: 7rem; }
  .table { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }
  td .mono { display: block; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; font-size: var(--fs-sm); }
  li label { display: flex; gap: var(--sp-2); align-items: center; }
  .totals, .note, .err { margin: 0; overflow-wrap: anywhere; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  .err, .danger { color: var(--error-ink); }
  form { display: grid; gap: var(--sp-3); }
</style>
