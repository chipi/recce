<script lang="ts">
  // Once, on a Mac with the browser on the Studio's computer: what macOS asks about, asked
  // together, at a moment the person chose.
  import { api, type PermissionState } from './api.ts';
  import { auth } from './auth.svelte.ts';
  import { plain } from './errors.ts';
  import Dialog from './library/Dialog.svelte';
  import Icon from './Icon.svelte';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';

  const said: Record<PermissionState, string> = { allowed: 'allowed', refused: 'refused', not_answered: 'not answered' };
  let open = $state(false);
  let asking = $state(false);
  let answers = $state<{ label: string; state: PermissionState }[] | null>(null);
  let error = $state('');

  $effect(() => {
    if (!auth.token) return;
    // A Studio without the route, or a token that is refused, shows nothing.
    api.permissionsDue().then((d) => (open = open || d.ask), () => undefined);
  });

  async function ask() {
    asking = true;
    error = '';
    try {
      answers = (await api.askPermissions()).places;
    } catch (err) {
      error = plain(err);
    } finally {
      asking = false;
    }
  }

  function close() {
    open = false;
    if (!answers) void api.askPermissions(true).catch(() => undefined);
  }
</script>

{#if open}
  <Dialog title="Let the Studio read your photographs" onclose={close}>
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
        <button type="button" class="btn primary" onclick={close}>Done</button>
      {:else}
        <button type="button" class="btn" onclick={close} disabled={asking}>Not now</button>
        <button type="button" class="btn primary" onclick={ask} disabled={asking}><Icon of={FolderOpen} />{asking ? 'Waiting for the answers…' : 'Ask now'}</button>
      {/if}
    </div>
  </Dialog>
{/if}

<style>
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-1); }
  li { display: flex; justify-content: space-between; gap: var(--sp-3); overflow-wrap: anywhere; }
  b { font-weight: 500; }
  .allowed { color: var(--truth-ink); }
  .refused { color: var(--error-ink); }
  .not_answered { color: var(--warn-ink); }
  .acts { display: flex; justify-content: flex-end; gap: var(--sp-2); }
</style>
