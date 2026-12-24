<script lang="ts">
  // Settings: how the Studio looks and moves, which engine and Recce server it talks to, and what
  // ships inside it, all kept in this browser; above them the catalogs, which the Studio keeps.
  import { onMount } from 'svelte';
  import { api } from '#lib/api.ts';
  import { auth, setToken } from '#lib/auth.svelte.ts';
  import { prefs, setMotion, setServer, setTheme } from '#lib/frame.svelte.ts';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import CatalogSettings from '#lib/CatalogSettings.svelte';
  import { catalogs } from '#lib/catalogs.svelte.ts';

  let health = $state<{ ok: boolean; version: string } | null>(null);
  let healthError = $state('');
  let server = $state(prefs.server);
  let token = $state('');
  let saved = $state('');

  onMount(() => {
    const ctrl = new AbortController();
    api
      .health(ctrl.signal)
      .then((h) => (health = h))
      .catch((e) => (healthError = (e as Error).message));
    return () => ctrl.abort();
  });
  function flash(what: string) {
    saved = what;
    setTimeout(() => saved === what && (saved = ''), 1500);
  }
  const licences = [
    ['IBM Plex Sans', 'SIL Open Font License 1.1', '/licenses/IBM-Plex-sans-OFL-1.1.txt'],
    ['IBM Plex Mono', 'SIL Open Font License 1.1', '/licenses/IBM-Plex-mono-OFL-1.1.txt'],
    ['IBM Plex Serif', 'SIL Open Font License 1.1', '/licenses/IBM-Plex-serif-OFL-1.1.txt'],
    ['Phosphor icons (phosphor-svelte)', 'MIT', '/licenses/phosphor-svelte-MIT.txt']
  ];
</script>

<Page
  title="Settings"
  lede={catalogs.view
    ? 'Catalogs belong to the Studio. The rest is kept in this browser only; another browser or computer starts from the defaults.'
    : 'Kept in this browser only; another browser or computer starts from the defaults.'}
>
  {#if catalogs.view}<CatalogSettings />{/if}
  <div class="grid">
    <Panel title="Appearance">
      <div class="opt">
        <span>Theme</span>
        <div class="seg" role="radiogroup" aria-label="Theme">
          <button role="radio" aria-checked={prefs.theme === 'dark'} class={[prefs.theme === 'dark' && 'on']} onclick={() => setTheme('dark')}>Dark</button>
          <button role="radio" aria-checked={prefs.theme === 'light'} class={[prefs.theme === 'light' && 'on']} onclick={() => setTheme('light')}>Light</button>
        </div>
      </div>
      <div class="opt">
        <span>Motion</span>
        <div class="seg" role="radiogroup" aria-label="Motion">
          <button role="radio" aria-checked={prefs.motion === 'system'} class={[prefs.motion === 'system' && 'on']} onclick={() => setMotion('system')}>As the system</button>
          <button role="radio" aria-checked={prefs.motion === 'reduced'} class={[prefs.motion === 'reduced' && 'on']} onclick={() => setMotion('reduced')}>Reduced</button>
        </div>
      </div>
      <p class="note">Reduced stops the interface's transitions and animations; "as the system" does the same when the system asks for less motion.</p>
    </Panel>

    <Panel title="Studio engine">
      <dl class="kv">
        <dt>Connection</dt>
        <dd>{#if health}<span class="ok">answering</span>{:else if healthError}<span class="err">{healthError}</span>{:else}<span class="unit">checking</span>{/if}</dd>
        {#if health}<dt>Version</dt><dd>{health.version}</dd>{/if}
        <dt>Token</dt><dd>{auth.refused ? 'refused' : auth.token ? 'set' : 'none'}</dd>
      </dl>
      <form
        class="row"
        onsubmit={(e) => {
          e.preventDefault();
          setToken(token.trim());
          token = '';
          flash('token');
        }}
      >
        <label class="field grow">New token<input class="input mono" type="password" placeholder="paste a token" bind:value={token} /></label>
        <button class="btn" type="submit" disabled={!token.trim()}>{saved === 'token' ? 'Saved' : 'Save'}</button>
      </form>
      {#if auth.token}<button class="btn small forget" onclick={() => setToken('')}>Forget the token</button>{/if}
    </Panel>

    <Panel title="Recce server">
      <form
        class="row"
        onsubmit={(e) => {
          e.preventDefault();
          setServer(server);
          flash('server');
        }}
      >
        <label class="field grow">Address<input class="input mono" placeholder="http://host:port" bind:value={server} /></label>
        <button class="btn" type="submit">{saved === 'server' ? 'Saved' : 'Save'}</button>
      </form>
      <p class="note">The full pass and shares go here. Its token is asked for each time and never stored.</p>
    </Panel>

    <Panel title="Bundled with the Studio">
      <ul class="lic">
        {#each licences as [name, licence, href] (name)}<li><span>{name}</span><a href={href}>{licence}</a></li>{/each}
      </ul>
      <p class="note">The Studio itself is MIT, as the rest of Recce.</p>
    </Panel>
  </div>
</Page>

<style>
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-4); align-items: start; }
  .grid :global(.sec) { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); display: grid; gap: var(--sp-3); }
  .grid :global(.sec > h2) { margin: 0; }
  .opt { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); }
  .seg { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; }
  .seg button { height: 26px; border: 0; background: transparent; padding: 0 var(--sp-3); border-radius: var(--r-2); color: var(--text-dim); cursor: pointer; }
  .seg button.on { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
  .row { display: flex; gap: var(--sp-2); align-items: end; }
  .grow { flex: 1; min-width: 0; }
  .forget { justify-self: start; }
  .ok { color: var(--truth-ink); }
  .lic { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); }
  .lic li { display: flex; justify-content: space-between; gap: var(--sp-3); }
  @media (max-width: 760px) { .grid { grid-template-columns: minmax(0, 1fr); } }
</style>
