<script lang="ts">
  // What servers hold of this project, and deleting it there. The project itself is not touched.
  import { onMount } from 'svelte';
  import { careApi, type ProjectHeld } from './careApi.ts';
  import { formatBytes } from './catalogs.ts';
  import { confirmWords, removedWords, type Removed } from './care.ts';
  import Dialog from './ui/Dialog.svelte';

  let { project, onchanged }: { project: string; onchanged: () => Promise<void> } = $props();
  let held = $state<ProjectHeld['servers']>([]);
  let shares = $state(false);
  let would = $state<Removed | null>(null);
  let result = $state('');
  let failed = $state('');
  let busy = $state(false);
  const linked = $derived(held.some((s) => s.shares));

  async function load() {
    try {
      held = (await careApi.projectHoldings(project)).servers;
    } catch (e) {
      failed = (e as Error).message;
    }
  }
  onMount(() => void load());

  async function step(run: () => Promise<void>) {
    busy = true;
    failed = '';
    try {
      await run();
    } catch (e) {
      failed = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  const ask = () =>
    step(async () => {
      result = '';
      would = await careApi.removeProjectHoldings(project, shares, true);
    });
  const remove = () =>
    step(async () => {
      result = removedWords(await careApi.removeProjectHoldings(project, shares, false));
      would = null;
      await load();
      await onchanged();
    });
</script>

{#each held as s (s.server_id)}
  <p class="line">
    {#if s.error}On {s.label}: not known ({s.error}){:else}On {s.label}: {s.jobs} job{s.jobs === 1 ? '' : 's'}, {formatBytes(s.bytes ?? 0)}{s.shares ? `, ${s.shares} share link${s.shares === 1 ? '' : 's'}` : ''}{/if}
  </p>
{/each}
{#if held.some((s) => !s.error)}
  <div><button class="btn small" disabled={busy} onclick={() => ((shares = false), void ask())}>Delete from the server…</button></div>
{/if}
{#if result}<p class="line" role="status">{result}</p>{/if}
{#if failed && !would}<p class="line err" role="alert">{failed}</p>{/if}

{#if would}
  <Dialog title="Delete this project from the server?" onclose={() => (would = null)}>
    <p class="line">{confirmWords(would)}</p>
    {#if linked}<label class="check"><input type="checkbox" bind:checked={shares} onchange={() => void ask()} />Also take down its share links</label>{/if}
    {#if failed}<p class="line err" role="alert">{failed}</p>{/if}
    <div class="acts">
      <button class="btn" onclick={() => (would = null)}>Cancel</button>
      <button class="btn danger" disabled={busy || !(would.jobs || would.shares)} onclick={(e) => e.detail < 2 && remove()}>Delete from the server</button>
    </div>
  </Dialog>
{/if}

<style>
  .line { margin: 0; color: var(--text-dim); font-size: var(--fs-sm); overflow-wrap: anywhere; }
  .err, .danger { color: var(--error-ink); }
  .check { display: flex; gap: var(--sp-2); align-items: center; }
</style>
