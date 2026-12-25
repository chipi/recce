<script lang="ts">
  // What macOS asks about, asked together, at a moment the person chose: in the setup, and in a
  // dialog of its own on a Studio that was set up before.
  import { api, type PermissionState } from './api.ts';
  import { plain } from './errors.ts';
  import Icon from './Icon.svelte';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';

  let { later, done, answered, laterLabel = 'Not now' }: { later: () => void; done: () => void; answered?: () => void; laterLabel?: string } = $props();

  const said: Record<PermissionState, string> = { allowed: 'allowed', refused: 'refused', not_answered: 'not answered' };
  let asking = $state(false);
  let answers = $state<{ label: string; state: PermissionState }[] | null>(null);
  let error = $state('');

  async function ask() {
    asking = true;
    error = '';
    try {
      answers = (await api.askPermissions()).places;
      answered?.();
    } catch (err) {
      error = plain(err);
    } finally {
      asking = false;
    }
  }
</script>

<p class="note">macOS asks before an app reads Pictures, Desktop, Downloads or a card. The Studio can ask for all of them now, so that no question waits unseen later. Answer each question as it appears.</p>
<ul>
  {#if answers}
    {#each answers as a (a.label)}<li><span>{a.label}</span><b class={a.state}>{said[a.state]}</b></li>{/each}
  {:else}
    {#each ['Pictures', 'Desktop', 'Downloads', 'Removable volumes'] as label (label)}<li><span>{label}</span></li>{/each}
  {/if}
</ul>
{#if answers}<p class="note">A refusal is changed in System Settings → Privacy &amp; Security → Files and Folders.</p>{/if}
{#if error}<p class="note err">{error}</p>{/if}
<div class="acts">
  {#if answers}
    <button type="button" class="btn primary" onclick={done}>Done</button>
  {:else}
    <button type="button" class="btn" onclick={later} disabled={asking}>{laterLabel}</button>
    <button type="button" class="btn primary" onclick={ask} disabled={asking}><Icon of={FolderOpen} />{asking ? 'Waiting for the answers…' : 'Ask now'}</button>
  {/if}
</div>

<style>
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-1); }
  li { display: flex; justify-content: space-between; gap: var(--sp-3); overflow-wrap: anywhere; }
  b { font-weight: 500; }
  .allowed { color: var(--truth-ink); }
  .refused { color: var(--error-ink); }
  .not_answered { color: var(--warn-ink); }
  .acts { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: var(--sp-2); }
</style>
