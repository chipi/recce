<script lang="ts">
  // What an import could not read, kept as received: how much, where, try again, delete.
  import { api, type SetAsideView } from './api.ts';
  import { formatBytes } from './catalogs.ts';
  import { plain } from './errors.ts';
  import { setAsideText } from './importing.ts';
  import { PROTECTED_HINT } from './projects.ts';
  import Icon from './Icon.svelte';
  import FileX from 'phosphor-svelte/lib/FileXIcon';
  import Retry from 'phosphor-svelte/lib/ArrowCounterClockwiseIcon';

  let { projectId, changed, locked = false }: { projectId: string; changed: unknown; locked?: boolean } = $props();
  let view = $state<SetAsideView | null>(null);
  let error = $state('');
  let asking = $state<number | null>(null);
  let busy = $state(false);

  let unread = $state('');
  const load = () =>
    api.setAside(projectId).then(
      (v) => ((view = v), (unread = '')),
      // A Studio without the route has nothing set aside to show.
      (e) => (unread = (e as { status?: number }).status === 404 ? '' : `The files an import set aside did not load: ${(e as Error).message}`)
    );
  $effect(() => {
    void changed;
    void load();
  });

  async function act(what: () => Promise<unknown>) {
    busy = true;
    error = '';
    try {
      await what();
      asking = null;
    } catch (e) {
      error = plain(e);
    }
    await load();
    busy = false;
  }
</script>

{#if unread}<p class="err" role="alert">{unread}</p>{/if}
{#if view?.count}
  <section class="aside">
    <details>
      <summary><Icon of={FileX} />{setAsideText(view)}</summary>
      {#if locked}<p class="faint">{PROTECTED_HINT}</p>{/if}
      <ul>
        {#each view.items as f (f.id)}
          <li>
            <span class="what">
              <span class="mono">{f.name}</span>
              <span class="faint">{f.reason}</span>
              <span class="mono faint">{f.path}</span>
            </span>
            <span class="mono">{formatBytes(f.bytes)}</span>
            <button type="button" class="btn small" disabled={busy} onclick={() => act(() => api.retrySetAside(projectId, f.id))}><Icon of={Retry} />Try again</button>
            {#if asking === f.id}
              <button type="button" class="btn small danger" disabled={busy} onclick={(e) => e.detail < 2 && act(() => api.deleteSetAside(projectId, f.id))}>Delete for good</button>
            {:else}
              <button type="button" class="btn small" disabled={locked} title={locked ? PROTECTED_HINT : undefined} onclick={() => (asking = f.id)}>Delete…</button>
            {/if}
          </li>
        {/each}
      </ul>
    </details>
    {#if error}<p class="err" role="alert">{error}</p>{/if}
  </section>
{/if}

<style>
  .aside { min-width: 0; font-size: var(--fs-sm); }
  summary { display: inline-flex; align-items: center; gap: var(--sp-1); cursor: pointer; color: var(--warn-ink); }
  ul { list-style: none; margin: var(--sp-2) 0 0; padding: 0; max-height: 18rem; overflow: auto; }
  li { display: grid; grid-template-columns: minmax(0, 1fr) auto auto auto; gap: var(--sp-3); align-items: center; padding: var(--sp-1) 0; border-top: 1px solid var(--border); }
  .what { display: grid; min-width: 0; overflow-wrap: anywhere; }
  .danger { color: var(--error-ink); }
  @media (max-width: 600px) { li { grid-template-columns: minmax(0, 1fr) auto; } }
</style>
