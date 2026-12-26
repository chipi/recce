<script lang="ts">
  // The Recce servers this Studio is linked to: which one is the default, whether each answers,
  // and linking, forgetting and leaving one. The Studio keeps the tokens; none is shown again.
  import { onMount } from 'svelte';
  import { api, type LinkedServer } from './api.ts';
  import LinkServer from './LinkServer.svelte';
  import ServerRow from './ServerRow.svelte';
  import PhoneNote from './PhoneNote.svelte';
  import Icon from './Icon.svelte';
  import Plus from 'phosphor-svelte/lib/PlusIcon';

  let list = $state<LinkedServer[] | null>(null);
  let failed = $state('');
  let linking = $state(false);

  async function load() {
    try {
      list = (await api.servers()).servers;
      failed = '';
    } catch (e) {
      failed = (e as Error).message;
    }
  }
  onMount(() => void load());
</script>

<section id="server" aria-labelledby="server-title">
  <header>
    <h2 id="server-title">Recce servers</h2>
    <button class="btn" onclick={() => (linking = true)}><Icon of={Plus} />Link a server</button>
  </header>
  <PhoneNote />
  {#if failed}<p class="err" role="alert">{failed}</p>{/if}
  {#if list && !list.length}
    <p class="box note">This Studio is not linked to a Recce server. Full passes and shares need one.</p>
  {:else if list}
    <ul>
      {#each list as s (s.id)}
        <ServerRow server={s} onchanged={load} />
      {/each}
    </ul>
    <p class="note">Render nodes of each: <a href="/nodes">Render nodes</a>.</p>
  {:else if !failed}
    <p class="note">Checking…</p>
  {/if}
</section>

{#if linking}
  <LinkServer onclose={() => (linking = false)} onlinked={() => ((linking = false), void load())} />
{/if}

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); scroll-margin-top: var(--sp-4); }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--sp-2); }
  h2 { font-size: var(--fs-xl); }
  .btn { height: 36px; }
  ul { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  .box { padding: var(--sp-4); background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); }
  .note { color: var(--text-dim); font-size: var(--fs-sm); }
  .err { color: var(--error-ink); }
</style>
