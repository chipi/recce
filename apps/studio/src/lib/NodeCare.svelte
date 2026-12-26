<script lang="ts">
  // What one render node holds, and the owner's commands to it. A command waits on the server
  // until the node next asks for work.
  import { careApi } from './careApi.ts';
  import { NO_COMMANDS, changedLimits, commandWords, formOf, holdsRows, limitsProblem, resetList, type Holds, type LimitsForm, type NodeCommand } from './care.ts';
  import Dialog from './ui/Dialog.svelte';
  import Menu from './library/Menu.svelte';

  let {
    server,
    node,
    onchanged
  }: {
    server: string;
    node: { id: string; name: string; task: unknown; takes_commands?: boolean; holds?: Holds; commands?: NodeCommand[]; keep_note?: string };
    onchanged: () => Promise<void>;
  } = $props();

  let asking = $state<'reset' | 'limits' | null>(null);
  let stopTask = $state(false);
  let form = $state<LimitsForm>({ keep: 24, cacheGb: 20, days: 0 });
  let busy = $state(false);
  let failed = $state('');
  const problem = $derived(node.holds ? limitsProblem(form, node.holds) : '');

  async function send(run: () => Promise<unknown>) {
    busy = true;
    failed = '';
    try {
      await run();
      asking = null;
      await onchanged();
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  function open(kind: 'reset' | 'limits') {
    failed = '';
    stopTask = false;
    if (node.holds) form = formOf(node.holds.limits);
    asking = kind;
  }
  function save(e: SubmitEvent) {
    e.preventDefault();
    const changes = node.holds ? changedLimits(form, node.holds.limits) : {};
    if (!Object.keys(changes).length) return (asking = null);
    void send(() => careApi.command(server, node.id, 'set_limits', changes));
  }
</script>

{#if node.holds}
  <dl class="kv">
    {#each holdsRows(node.holds) as [name, value] (name)}<dt>{name}</dt><dd>{value}</dd>{/each}
  </dl>
{/if}
{#if node.keep_note}<p class="note warn">This node keeps results longer than the server takes them: {node.keep_note}.</p>{/if}
{#each (node.commands ?? []).slice(0, 2) as c (c.id)}
  <p class={['note', c.state === 'refused' && 'warn']} role="status">{commandWords(c)}</p>
{/each}
{#if node.takes_commands}
  <div class="acts">
    <Menu label={`Clean up ${node.name}`} cls="btn small">
      {#snippet button()}Clean up…{/snippet}
      {#snippet children(close)}
        <button class="item" disabled={busy} onclick={() => (close(), void send(() => careApi.command(server, node.id, 'clear_cache')))}>Clear cache</button>
        <button class="item" disabled={!node.holds} onclick={() => (close(), open('limits'))}>Limits…</button>
        <button class="item danger" onclick={() => (close(), open('reset'))}>Reset node…</button>
      {/snippet}
    </Menu>
  </div>
{:else if node.takes_commands === false}
  <p class="note">{NO_COMMANDS}</p>
{/if}
{#if failed && !asking}<p class="note err" role="alert">{failed}</p>{/if}

{#if asking === 'reset'}
  <Dialog title={`Reset ${node.name}?`} onclose={() => (asking = null)}>
    <p class="note">These are removed from the node:</p>
    <ul>{#each resetList(node.holds, stopTask) as line (line)}<li>{line}</li>{/each}</ul>
    <p class="note">The node stays paired and keeps its limits.{node.task && !stopTask ? ' It waits for the running task to end first.' : ''}</p>
    {#if node.task}<label class="check"><input type="checkbox" bind:checked={stopTask} />Also stop the running task</label>{/if}
    {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
    <div class="acts">
      <button class="btn" onclick={() => (asking = null)}>Cancel</button>
      <button class="btn danger" disabled={busy} onclick={(e) => e.detail < 2 && send(() => careApi.command(server, node.id, 'reset', {}, stopTask))}>Reset node</button>
    </div>
  </Dialog>
{:else if asking === 'limits'}
  <Dialog title={`Limits of ${node.name}`} onclose={() => (asking = null)}>
    <form onsubmit={save}>
      <label class="field">Keep a result that could not be handed in, hours<input class="input" type="number" min="1" max="336" step="1" required bind:value={form.keep} /></label>
      <label class="field">Cache size, GB<input class="input" type="number" min="0" step="any" required bind:value={form.cacheGb} /></label>
      <label class="field">Remove inputs unused for, days (0: keep them)<input class="input" type="number" min="0" max="90" step="1" required bind:value={form.days} /></label>
      <p class="note">A smaller cache is emptied down to the new size. Memory and threads are set when the node is installed.</p>
      {#if problem}<p class="note err" role="alert">{problem}</p>{/if}
      {#if failed}<p class="note err" role="alert">{failed}</p>{/if}
      <div class="acts">
        <button class="btn" type="button" onclick={() => (asking = null)}>Cancel</button>
        <button class="btn primary" type="submit" disabled={busy || !!problem}>Set limits</button>
      </div>
    </form>
  </Dialog>
{/if}

<style>
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
  .note { color: var(--text-dim); font-size: var(--fs-sm); margin: 0; overflow-wrap: anywhere; }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
  .check { display: flex; gap: var(--sp-2); align-items: center; }
  ul { margin: 0; padding-left: 1.2rem; font-size: var(--fs-sm); }
  form { display: grid; gap: var(--sp-3); }
  .danger { color: var(--error-ink); }
</style>
