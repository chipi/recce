<script lang="ts">
  // What an abandoned move left in the old place, once that can be seen again (ADR-0006).
  // Nothing goes by itself.
  import { reason } from './catalogs.ts';
  import { oldCopiesText, oldPlaces, stuck, type OldCopies, type OldCopiesView } from './storage.ts';
  import Icon from './Icon.svelte';
  import Warning from 'phosphor-svelte/lib/WarningIcon';

  let { catalog, at, onanswer }: { catalog: { id: string; name: string }; at: unknown; onanswer: (got: OldCopiesView) => void } = $props();

  let got = $state<OldCopiesView>({ items: [] });
  let asking = $state<OldCopies | null>(null);
  let typed = $state('');
  let error = $state('');
  let unread = $state('');
  let said = $state('');
  let busy = $state(false);

  // Only the newest answer counts: one asked for before an action must not undo it.
  let asked = 0;
  async function load() {
    const turn = ++asked;
    try {
      const answer = await stuck.oldCopies(catalog.id);
      if (turn !== asked) return;
      unread = '';
      got = answer;
      onanswer(answer);
    } catch (e) {
      // The rows stay, and so does the asking that goes with them.
      if (turn === asked) unread = reason(e);
    }
  }
  // Asked again with the storage figures, which are asked for while a place is being measured.
  $effect(() => {
    void at;
    void load();
  });

  async function act(work: () => Promise<void>) {
    busy = true;
    error = '';
    try {
      await work();
      await load();
    } catch (e) {
      error = reason(e);
    } finally {
      busy = false;
    }
  }
  const remove = () =>
    act(async () => {
      const got = await stuck.removeOld(asking!.move, typed);
      said = got.kept ? `${got.removed} removed; ${got.kept} kept, because they or their new copies are not as they were copied.` : `${got.removed} removed.`;
      asking = null;
    });
</script>

{#each got.items as item (`${item.move}:${item.cause}`)}
  <div class="old">
    <div>
      <p>{oldCopiesText(item)}</p>
      {#if !item.removable}
        <ul class="paths">{#each item.paths as path (path)}<li class="mono">{path}</li>{/each}</ul>
      {/if}
    </div>
    <span class="acts">
      {#if item.removable}<button class="btn" onclick={() => ((typed = ''), (error = ''), (asking = item))}>Remove…</button>{/if}
      {#if item.takeable}
        <button class="btn" disabled={busy} title="Move the files the current folder lacks into it; nothing there is overwritten" onclick={() => act(async () => void (await stuck.takeIn(item.move)))}>Take in</button>
      {/if}
      <button class="btn" disabled={busy} onclick={() => act(async () => void (await stuck.keepOld(item.move, item.cause)))}>{item.takeable ? 'Leave' : 'Keep'}</button>
    </span>
  </div>
{/each}
{#each oldPlaces(got) as place (place.disk)}
  <div class="old">
    <p class={[place.state === 'unreachable' ? 'warn' : 'faint']} role="status">{#if place.state === 'unreachable'}<Icon of={Warning} />{/if}{place.text}</p>
  </div>
{/each}
{#if said}<p class="note" role="status">{said}</p>{/if}
{#if error && !asking}<p class="err" role="alert">{error}</p>{/if}
{#if unread}<p class="err" role="alert">The old copies could not be read: {unread}</p>{/if}

{#if asking}
  <dialog {@attach (d: HTMLDialogElement) => d.showModal()} onclose={() => (asking = null)} aria-labelledby="old-copies">
    <div class="ask">
      <h3 id="old-copies">Remove the old copies</h3>
      <p>{oldCopiesText(asking)}.</p>
      <p>A file is removed only while it and its new copy are both as they were copied. This cannot be undone.</p>
      <label class="field">Type “{catalog.name}” to confirm<input class="input" autocomplete="off" bind:value={typed} /></label>
      {#if error}<p class="err" role="alert">{error}</p>{/if}
      <div class="acts">
        <button class="btn" onclick={() => (asking = null)}>Cancel</button>
        <button class="btn danger" disabled={busy || typed !== catalog.name} onclick={remove}>Remove</button>
      </div>
    </div>
  </dialog>
{/if}

<style>
  .old { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--sp-2) var(--sp-4); padding: var(--sp-2) 0; border-top: 1px solid var(--border); }
  .old > div { min-width: 0; flex: 1; overflow-wrap: anywhere; }
  .old > p { min-width: 0; overflow-wrap: anywhere; }
  .warn { display: flex; align-items: center; gap: var(--sp-2); color: var(--warn-ink); }
  .paths { margin: 0; padding: 0; list-style: none; color: var(--text-dim); max-height: 8rem; overflow: auto; }
  .acts { display: flex; justify-content: flex-end; gap: var(--sp-2); }
  .btn { height: 36px; }
  .danger { color: var(--error-ink); }
  dialog { width: min(440px, calc(100vw - 32px)); padding: var(--sp-4); background: var(--bg-panel); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); }
  dialog::backdrop { background: var(--scrim); }
  .ask { display: grid; gap: var(--sp-3); overflow-wrap: anywhere; }
</style>
