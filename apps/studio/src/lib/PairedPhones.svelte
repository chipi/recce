<script lang="ts">
  // The phones that hold a token of their own, and taking one away.
  import { onMount } from 'svelte';
  import { api, ApiError, type PairedPhone } from './api.ts';
  import { auth } from './auth.svelte.ts';
  import { pairedWords, usedAgoWords } from './phones.ts';
  import Icon from './Icon.svelte';
  import Switch from './ui/Switch.svelte';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import Lock from 'phosphor-svelte/lib/LockSimpleIcon';

  /** `waiting`: a code is live, so a phone may join at any moment. */
  let { waiting = false }: { waiting?: boolean } = $props();
  let phones = $state<PairedPhone[] | null>(null);
  let notOwner = $state(false);
  let error = $state('');
  let asking = $state('');
  let removing = $state('');
  let now = $state(Date.now() / 1000);
  // Undefined while not read, and on a Studio from before the setting.
  let mayRun = $state<boolean | undefined>(undefined);
  let saving = $state(false);

  async function flip() {
    saving = true;
    try {
      mayRun = (await api.setStudioSettings({ phones_run_passes: !mayRun })).phones_run_passes;
      error = '';
    } catch (e) {
      error = `The setting was not saved: ${(e as Error).message}`;
    } finally {
      saving = false;
    }
  }

  async function load() {
    try {
      phones = (await api.pairings()).pairings;
      notOwner = false;
      error = '';
      mayRun = (await api.studioSettings()).phones_run_passes;
    } catch (e) {
      notOwner = (e as ApiError).status === 403;
      if (notOwner) phones = null;
      else error = `The paired phones did not load: ${(e as Error).message}`;
    }
    now = Date.now() / 1000;
  }
  $effect(() => {
    void auth.token;
    void load();
  });
  $effect(() => {
    if (!waiting) return;
    const t = setInterval(load, 3000);
    // Once more as the code goes: a phone may have joined since the last look.
    return () => (clearInterval(t), void load());
  });
  onMount(() => {
    const t = setInterval(() => (now = Date.now() / 1000), 30000);
    return () => clearInterval(t);
  });

  async function remove(e: MouseEvent, id: string) {
    if (asking !== id) return void (asking = id);
    // A double click on Remove is not a yes to "Remove?".
    if (e.detail > 1) return;
    removing = id;
    let failed = '';
    try {
      await api.removePairing(id);
    } catch (err) {
      // 404: it is gone already, which the list will show.
      if ((err as ApiError).status !== 404) failed = `The phone was not removed: ${(err as Error).message}`;
    }
    await load();
    error = failed || error;
    asking = removing = '';
  }
</script>

<section aria-labelledby="phones-title">
  <h2 id="phones-title">Paired phones</h2>
  {#if notOwner}
    <p class="box note line"><Icon of={Lock} />Only the Studio's own token manages phones</p>
  {:else}
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    {#if mayRun !== undefined}
      <div class="box opt">
        <div class="who">
          <b>Phones may start and stop passes</b>
          <span class="note">From a project's screen in the app: a first look, a full pass, a product added to the last pass, and Stop. Every paired phone may.</span>
        </div>
        <Switch on={mayRun} label="Phones may start and stop passes" disabled={saving} onflip={flip} />
      </div>
    {/if}
    {#if phones && !phones.length}
      <p class="box note line"><Icon of={DeviceMobile} />No phone is paired.</p>
    {:else if phones}
      <ul class="box">
        {#each phones as p (p.id)}
          <li>
            <Icon of={DeviceMobile} size={20} />
            <div class="who">
              <b>{p.client_name || 'Phone'}</b>
              <span class="note">{pairedWords(p, now)} · {usedAgoWords(p, now)}</span>
            </div>
            <div class="acts">
              <button class={['btn', asking === p.id && 'sure']} disabled={removing === p.id} onclick={(e) => remove(e, p.id)} aria-label="{asking === p.id ? 'Remove?' : 'Remove'} {p.client_name}">
                <Icon of={Trash} />{asking === p.id ? 'Remove?' : 'Remove'}
              </button>
              {#if asking === p.id}<button class="btn" disabled={removing === p.id} onclick={() => (asking = '')}>Cancel</button>{/if}
            </div>
          </li>
        {/each}
      </ul>
    {:else if !error}
      <p class="note">Checking…</p>
    {/if}
  {/if}
</section>

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); }
  h2 { font-size: var(--fs-xl); }
  .box { background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3); }
  .opt { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); padding: var(--sp-3) var(--sp-4); }
  .line { display: flex; align-items: center; gap: var(--sp-2); padding: var(--sp-4); }
  ul { list-style: none; margin: 0; padding: 0; }
  li { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-3); padding: var(--sp-3) var(--sp-4); border-top: 1px solid var(--border); }
  li:first-child { border-top: 0; }
  .who { display: grid; gap: var(--sp-1); flex: 1 1 200px; min-width: 0; overflow-wrap: anywhere; }
  .who b { font-weight: 500; }
  .acts { display: flex; gap: var(--sp-2); margin-left: auto; }
  .btn { height: 36px; }
  .sure { color: var(--error-ink); border-color: var(--error-ink); }
</style>
