<script lang="ts">
  import '@fontsource/ibm-plex-sans/400.css';
  import '@fontsource/ibm-plex-sans/500.css';
  import '@fontsource/ibm-plex-sans/600.css';
  import '@fontsource/ibm-plex-mono/400.css';
  import '@fontsource/ibm-plex-mono/500.css';
  import '@fontsource/ibm-plex-serif/400.css';
  import '@fontsource/ibm-plex-serif/500.css';
  import '../app.css';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { auth, setToken, signInFromAddress } from '#lib/auth.svelte.ts';
  import UploadChip from '#lib/UploadChip.svelte';
  import { job } from '#lib/uploads.svelte.ts';
  import { frame, prefs, setTheme, type Command } from '#lib/frame.svelte.ts';
  import Icon from '#lib/Icon.svelte';
  import MagnifyingGlass from 'phosphor-svelte/lib/MagnifyingGlassIcon';
  import Sun from 'phosphor-svelte/lib/SunIcon';
  import Moon from 'phosphor-svelte/lib/MoonIcon';
  import Key from 'phosphor-svelte/lib/KeyIcon';
  import Info from 'phosphor-svelte/lib/InfoIcon';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import Folders from 'phosphor-svelte/lib/FoldersIcon';
  import Gear from 'phosphor-svelte/lib/GearIcon';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';
  import FlowArrow from 'phosphor-svelte/lib/FlowArrowIcon';
  import Notifications from '#lib/Notifications.svelte';
  import FirstRun from '#lib/FirstRun.svelte';
  import Setup from '#lib/setup/Setup.svelte';
  import { checkSetup, runSetupAgain, setup } from '#lib/setup.svelte.ts';
  import { computer, dropAsk, followComputer, waiting } from '#lib/programs.svelte.ts';
  import ProgramsDialog from '#lib/ProgramsDialog.svelte';
  import ThisComputer from '#lib/ThisComputer.svelte';
  import CatalogMenu from '#lib/CatalogMenu.svelte';
  import { catalogs, followCatalogs, loadCatalogs } from '#lib/catalogs.svelte.ts';
  import MovingNotice from '#lib/MovingNotice.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import { untrack } from 'svelte';
  import { fitted } from '#lib/fit.ts';
  import { isBare } from '#lib/phone/results.ts';
  import Images from 'phosphor-svelte/lib/ImagesIcon';
  import Broadcast from 'phosphor-svelte/lib/BroadcastIcon';
  import ChartBar from 'phosphor-svelte/lib/ChartBarIcon';
  import ListChecks from 'phosphor-svelte/lib/ListChecksIcon';
  import ShareNetwork from 'phosphor-svelte/lib/ShareNetworkIcon';
  import DownloadSimple from 'phosphor-svelte/lib/DownloadSimpleIcon';
  import Faders from 'phosphor-svelte/lib/FadersIcon';
  import CaretRight from 'phosphor-svelte/lib/CaretRightIcon';

  let { children } = $props();
  let draft = $state('');
  let paletteOpen = $state(false);
  let query = $state('');
  let active = $state(0);
  let paletteInput = $state<HTMLInputElement>();

  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);
  const path = $derived(page.url.pathname);
  // The phone's pages have none of the Studio's bars, and read nothing a paired phone is refused.
  const bare = $derived(isBare(path));
  const sizeChip = $derived(frame.chips[0]);

  const globalCommands: Command[] = [
    { id: 'projects', label: 'Go to projects', run: () => goto('/') },
    { id: 'pair', label: 'Pair a phone', run: () => goto('/pairing') },
    { id: 'workflows', label: 'Open workflows', run: () => goto('/workflows') },
    { id: 'settings', label: 'Open settings', run: () => goto('/settings') },
    { id: 'theme', label: 'Switch to the other theme', hint: 'light, dark', run: () => setTheme(prefs.theme === 'dark' ? 'light' : 'dark') },
    { id: 'token', label: 'Sign in', run: () => openToken() },
    { id: 'setup', label: 'Run the setup again', run: () => void runSetupAgain() },
    { id: 'about', label: 'About Recce Studio', hint: 'version, help', run: () => goto('/about') },
    { id: 'licences', label: 'Licences', run: () => goto('/about/licences') }
  ];
  const commands = $derived([...frame.commands, ...globalCommands]);
  const shown = $derived(
    commands.filter((c) => {
      const q = query.trim().toLowerCase();
      return !q || c.label.toLowerCase().includes(q) || (c.hint ?? '').toLowerCase().includes(q);
    })
  );

  function openPalette() {
    query = '';
    active = 0;
    paletteOpen = true;
    queueMicrotask(() => paletteInput?.focus());
  }
  function runCommand(c: Command | undefined) {
    if (!c) return;
    paletteOpen = false;
    setup.open = false;
    c.run();
  }
  function openToken() {
    draft = auth.token;
    auth.prompt = true;
  }
  // A refusal anywhere opens the prompt with the current token in it.
  // The open catalog changed, here or elsewhere: a project page shows a project that is no longer there.
  let seenCatalog = '';
  $effect(() => {
    // The setup opens another catalog itself: the page behind it is looked at when it closes.
    if (setup.open) return;
    const open = catalogs.view?.open ?? '';
    const was = seenCatalog;
    seenCatalog = open;
    if (was && open && was !== open && page.url.pathname.startsWith('/projects/')) void goto('/');
  });

  // Asked once a token is there. A link followed while the setup is up closes it.
  $effect(() => {
    if (auth.token && !bare) untrack(() => void checkSetup());
  });
  // A pass that waits for a download is dropped with the page it was asked on.
  $effect(() => {
    void path;
    untrack(() => {
      setup.open = false;
      dropAsk();
    });
  });
  $effect(() => {
    void auth.token;
    if (bare) return;
    return untrack(followComputer);
  });
  let quiet = $state(false);
  const flow = $derived(setup.open && !!setup.view && !auth.refused);

  $effect(() => {
    if (auth.prompt) draft = auth.token;
  });

  // The open catalog's move: its pages answer 503 until it ends, and say so instead.
  const move = $derived(catalogs.view?.catalogs.find((c) => c.id === catalogs.view?.open)?.move);
  const closed = $derived(!!move?.running && (path === '/' || path.startsWith('/projects/')));
  const anyMoving = $derived(!!catalogs.view?.catalogs.some((c) => c.move?.running));
  $effect(() => {
    if (!anyMoving) return;
    const timer = setInterval(() => void loadCatalogs(), 2000);
    return () => clearInterval(timer);
  });

  // Once for the whole app; again with another token.
  $effect(() => {
    void auth.token;
    if (bare) return;
    return untrack(followCatalogs);
  });

  function onKey(e: KeyboardEvent) {
    if (bare) return;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      if (paletteOpen) paletteOpen = false;
      else openPalette();
      return;
    }
    if (e.key === 'Escape') {
      paletteOpen = false;
      auth.prompt = false;
    }
  }
  function onPaletteKey(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      active = Math.min(shown.length - 1, active + 1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      active = Math.max(0, active - 1);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      runCommand(shown[active]);
    }
  }
  const tabIcons = { live: Broadcast, report: ChartBar, jobs: ListChecks, shares: ShareNetwork, import: DownloadSimple, library: Images, develop: Faders };
  const nav = [
    { href: '/', label: 'Projects', icon: Folders },
    { href: '/pairing', label: 'Pair a phone', icon: DeviceMobile },
    { href: '/nodes', label: 'Render nodes', icon: HardDrives },
    { href: '/workflows', label: 'Workflows', icon: FlowArrow },
    { href: '/settings', label: 'Settings', icon: Gear }
  ];
</script>

<!-- A link followed in this tab, and a page closed while photographs are still being sent. -->
<svelte:window onkeydown={onKey} onhashchange={signInFromAddress} onbeforeunload={(e) => job.running() && e.preventDefault()} />

{#if bare}
  {@render children()}
{:else}
<div class={['shell', flow && 'flow']}>
  {#if flow}
  <main><Setup /></main>
  {:else}
  <header class="top" {@attach fitted}>
    <a class="brand" href="/" aria-label="Recce Studio, projects"><i></i><span>Recce</span></a>
    {#if frame.crumbs.length}<CatalogMenu />{/if}
    <nav class={['crumbs', !frame.crumbs.length && 'menubar']} aria-label="Where you are" data-part={frame.crumbs.length ? 'name' : undefined}>
      {#if frame.crumbs.length}
        {#each frame.crumbs as c, i (i)}
          {#if i}<span class={['sep', i > 1 && 'more']}><Icon of={CaretRight} size={12} /></span>{/if}
          {#if i === 0 && c.href}
            <a href={c.href} class="home more" title={c.label}><span class="homeicon"><Icon of={Folders} /></span><span class="homeword">{c.label}</span></a>
          {:else if c.href}<a href={c.href} class={[c.mono && 'mono', i !== 1 && 'more']}>{c.label}</a>{:else}<b class={[c.mono && 'mono', i !== 1 && 'more']}>{c.label}</b>{/if}
        {/each}
      {:else}
        {#each nav as n, i (n.href)}
          <a href={n.href} class={['nav', path === n.href && 'on']} aria-current={path === n.href ? 'page' : undefined}><Icon of={n.icon} on={path === n.href} /><span class="navlabel">{n.label}</span></a>
          {#if i === 0}<CatalogMenu />{/if}
        {/each}
      {/if}
    </nav>
    {#if frame.tabs.length}
      <nav class="tabs" aria-label="Project pages" data-part="pages">
        {#each frame.tabs as t (t.href)}<a href={t.href} class={[t.on && 'on']} aria-current={t.on ? 'page' : undefined} title={t.label}>{#if t.icon}<Icon of={tabIcons[t.icon]} size={14} on={t.on} />{/if}<span class="tablabel">{t.label}</span></a>{/each}
      </nav>
    {/if}
    <!-- The first chip is the size's: always whole, on the row below if need be. -->
    {#if frame.chips.length}
      <div class="chips" data-part="state">
        <span class={['chip', sizeChip.tone]} title={sizeChip.title}>{sizeChip.label} <b class={[sizeChip.text && 'text']}>{sizeChip.value}</b></span>
      </div>
      <div class="chips" data-part="state">
        {#each frame.chips.slice(1) as c (c.label)}
          <span class={['chip', c.tone]} title={c.title} data-extra>{c.label} <b class={[c.text && 'text']}>{c.value}</b></span>
        {/each}
      </div>
    {/if}
    <div class="break" data-part="break"></div>
    <div class="controls">
      <button class="iconbtn search" onclick={openPalette} aria-label="Commands">
        <Icon of={MagnifyingGlass} /><span class="label">Commands</span><span class="kbd">{isMac ? '⌘K' : 'Ctrl K'}</span>
      </button>
      {#if frame.crumbs.length}
        <a class="iconbtn pair" href="/pairing" aria-label="Pair a phone" title="Pair a phone"><Icon of={DeviceMobile} /></a>
      {/if}
      <Notifications />
      <a class="iconbtn" href="/about" aria-label="About and help" title="About and help" aria-current={path === '/about' ? 'page' : undefined}><Icon of={Info} on={path.startsWith('/about')} /></a>
      <button
        class="iconbtn"
        onclick={() => setTheme(prefs.theme === 'dark' ? 'light' : 'dark')}
        aria-label={prefs.theme === 'dark' ? 'Switch to the light theme' : 'Switch to the dark theme'}
        title={prefs.theme === 'dark' ? 'Light theme' : 'Dark theme'}
      >
        <Icon of={prefs.theme === 'dark' ? Sun : Moon} />
      </button>
      <div class="tokwrap">
        <button
          class={['iconbtn', (!auth.token || auth.refused) && 'warn']}
          onclick={() => (auth.prompt ? (auth.prompt = false) : openToken())}
          aria-expanded={auth.prompt}
          aria-label={auth.refused ? 'Sign in again' : auth.token ? 'Signed in' : 'Not signed in'}
          title={auth.refused ? 'Sign in again' : auth.token ? 'Signed in' : 'Not signed in'}
        >
          <Icon of={Key} on={!!auth.token && !auth.refused} />
        </button>
        {#if auth.prompt}
          <form
            class="pop"
            onsubmit={(e) => {
              e.preventDefault();
              setToken(draft.trim());
            }}
          >
            {#if auth.failed}
              <p class="note err" role="alert">{auth.failed}</p>
            {:else if auth.refused}
              <p class="note err" role="alert">The Studio did not accept this sign-in.</p>
            {/if}
            <p class="note">A Studio with sign-in links is opened with its link: <code>recon studio --login-link</code> on its computer makes one. Else paste the token it printed when it started.</p>
            <label class="field">Studio token
              <!-- svelte-ignore a11y_autofocus -->
              <input class="input mono" type="password" bind:value={draft} autofocus />
            </label>
            <div class="acts">
              <button class="btn small" type="button" onclick={() => (auth.prompt = false)}>Cancel</button>
              <button class="btn small primary" type="submit">Sign in</button>
            </div>
          </form>
        {/if}
      </div>
    </div>
  </header>
  <main>{#if closed && move}<MovingNotice {move} />{:else}{@render children()}{/if}</main>
  {#if computer.view?.state === 'failed' && !quiet && path !== '/settings' && path !== '/nodes'}
    <div class="failed">
      <Banner tone="warn" ondismiss={() => (quiet = true)}><ThisComputer /></Banner>
    </div>
  {/if}
  {#if waiting.ask}{#key waiting.ask}<ProgramsDialog needed={waiting.ask.needed} />{/key}{/if}
  {#if setup.checked}<FirstRun />{/if}
  {/if}
  {#if catalogs.refused}
    <Banner floating ondismiss={() => (catalogs.refused = '')}>{catalogs.refused}</Banner>
  {/if}
</div>
{/if}

{#if !bare}<UploadChip />{/if}

{#if paletteOpen && !bare}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="palette" onclick={(e) => e.target === e.currentTarget && (paletteOpen = false)}>
    <div class="box" role="dialog" aria-label="Commands">
      <input bind:this={paletteInput} bind:value={query} oninput={() => (active = 0)} onkeydown={onPaletteKey} placeholder="Type a command" aria-label="Command"
        role="combobox" aria-autocomplete="list" aria-expanded="true" aria-controls="palette-list" aria-activedescendant={shown[active] ? `command-${shown[active].id}` : undefined} />
      <ul role="listbox" id="palette-list" aria-label="Commands">
        {#each shown as c, i (c.id)}
          <!-- svelte-ignore a11y_click_events_have_key_events -->
          <li role="option" id="command-{c.id}" {@attach (node) => { if (i === active) node.scrollIntoView({ block: 'nearest' }); }} aria-selected={i === active} class={[i === active && 'act']} onclick={() => runCommand(c)} onmousemove={() => (active = i)}>
            <span>{c.label}</span>{#if c.hint}<code>{c.hint}</code>{/if}
          </li>
        {:else}
          <li class="none">No command matches.</li>
        {/each}
      </ul>
      <div class="foot">Arrow keys choose, Enter runs, Esc closes.</div>
    </div>
  </div>
{/if}

<style>
  .shell { display: grid; grid-template-rows: auto minmax(0, 1fr); height: 100dvh; }
  .shell.flow { grid-template-rows: minmax(0, 1fr); }
  main { min-height: 0; overflow: auto; }
  .failed { position: fixed; left: 50%; bottom: var(--sp-4); transform: translateX(-50%); z-index: 4; width: max-content; max-width: min(560px, calc(100% - 32px)); box-shadow: var(--shadow-pop); }
  .top {
    display: flex; align-items: center; gap: var(--sp-2) var(--sp-3); padding: 0 var(--sp-4); min-width: 0; min-height: 48px;
    background: var(--bg-panel); border-bottom: 1px solid var(--border); position: relative; z-index: 5;
  }
  .brand { display: flex; align-items: center; gap: var(--sp-2); font-weight: 600; letter-spacing: .02em; color: var(--text); flex: none; }
  .brand:hover { text-decoration: none; }
  .brand i {
    width: 14px; height: 14px; border-radius: var(--r-1); display: block;
    background: conic-gradient(from 210deg, var(--accent), var(--new), var(--truth), var(--accent));
  }
  .crumbs { display: flex; gap: var(--sp-2); align-items: center; color: var(--text-dim); white-space: nowrap; min-width: 0; flex: none; }
  /* The five pages keep their names whole; a narrow window shows their icons. */
  .crumbs.menubar { flex: 0 1 auto; overflow-x: auto; }
  .crumbs a { color: var(--text-dim); }
  .crumbs a:hover { color: var(--text); text-decoration: none; }
  .crumbs b { color: var(--text); font-weight: 500; }
  .crumbs .sep { color: var(--text-faint); display: inline-flex; }
  .crumbs .home { display: inline-flex; align-items: center; }
  .homeicon { display: none; }
  .crumbs .nav { position: relative; display: inline-flex; align-items: center; gap: var(--sp-1); height: 28px; padding: 0 var(--sp-2); border-radius: var(--r-2); }
  .crumbs .nav:hover { background: var(--bg-hover); }
  .crumbs .nav.on { color: var(--text); background: var(--bg-field); }
  .tabs { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; flex: none; }
  .tabs a { position: relative; height: 24px; display: inline-flex; align-items: center; gap: var(--sp-1); padding: 0 var(--sp-3); border-radius: var(--r-2); color: var(--text-dim); transition: background var(--dur-fast), color var(--dur-fast); }
  .tabs a:hover { color: var(--text); text-decoration: none; }
  .tabs a.on { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
  .chips { display: flex; gap: var(--sp-2); align-items: center; flex: none; }
  .chips .chip:global([hidden]) { display: none; }
  .chips:not(:has(.chip:global(:not([hidden])))) { display: none; }
  .break { display: none; }
  .controls { display: flex; align-items: center; gap: var(--sp-3); margin-left: auto; flex: none; }
  .iconbtn.warn { color: var(--warn-ink); }
  a.iconbtn:hover { text-decoration: none; }
  .tokwrap { position: relative; }
  .pop {
    position: absolute; right: 0; top: 36px; width: 300px; display: grid; gap: var(--sp-3); padding: var(--sp-4);
    background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop);
  }
  .pop .acts { display: flex; justify-content: flex-end; gap: var(--sp-2); }

  .palette {
    position: fixed; inset: 0; background: var(--scrim); display: flex; align-items: flex-start; justify-content: center;
    padding: 14vh var(--sp-4) 0; z-index: 20; backdrop-filter: blur(3px);
  }
  .palette .box { width: 560px; max-width: 100%; background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3); box-shadow: var(--shadow-pop); overflow: hidden; }
  .palette input { width: 100%; border: 0; border-bottom: 1px solid var(--border); background: transparent; padding: var(--sp-4); font-size: var(--fs-xl); outline: none; }
  .palette ul { list-style: none; margin: 0; padding: var(--sp-2); max-height: 340px; overflow: auto; }
  .palette li { display: flex; align-items: center; gap: var(--sp-3); padding: var(--sp-2) var(--sp-3); border-radius: var(--r-2); cursor: pointer; }
  .palette li.act { background: var(--accent-soft); }
  .palette li.none { color: var(--text-faint); cursor: default; }
  .palette li code { margin-left: auto; font: var(--fs-xs) var(--mono); color: var(--text-faint); }
  .palette .foot { padding: var(--sp-3) var(--sp-4); border-top: 1px solid var(--border); color: var(--text-dim); font-size: var(--fs-sm); line-height: 1.45; }

  /* The shapes of a project's bar (#lib/fit.ts measures which one holds everything whole). */
  .top:global([data-search='icon']) .search .label { display: none; }
  .top:global([data-projects='icon']) .homeicon { display: inline-flex; }
  .top:global([data-projects='icon']) .homeword,
  .top:global([data-tabs='icons']) .tablabel { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .top:global([data-tabs='icons']) .tabs a { min-width: 32px; justify-content: center; padding: 0 var(--sp-2); }
  .top:global(:is([data-rows='2'], [data-rows='3'])) { flex-wrap: wrap; padding-block: var(--sp-2); }
  .top:global(:is([data-rows='2'], [data-rows='3'])) .break { display: block; order: 2; flex: 0 0 100%; margin-top: calc(-1 * var(--sp-2)); }
  .top:global(:is([data-rows='2'], [data-rows='3'])) :is(.tabs, .chips) { order: 3; }
  .top:global([data-rows='3']) .crumbs { order: 1; flex: 0 0 100%; white-space: normal; flex-wrap: wrap; }
  .top:global([data-rows='3']) .crumbs b,
  .top:global([data-rows='3']) .crumbs a { min-width: 0; overflow-wrap: anywhere; }
  /* Below a row of its own the name stands alone: the active tab names the page. */
  .top:global(:is([data-rows='2'], [data-rows='3'])) .crumbs :is(.more:not(.home), .sep) { display: none; }

  @media (max-width: 1100px) {
    .search .label { display: none; }
  }
  @media (max-width: 960px) {
    .navlabel { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  }
  @media (max-width: 900px) {
    .controls .search .kbd { display: none; }
    /* The name and the way back are enough: the active tab names the page. */
    .crumbs:has(~ .tabs) :is(.more:not(.home), .sep) { display: none; }
  }
  @media (max-width: 700px) {
    .top { gap: var(--sp-2); padding-inline: var(--sp-3); }
    .search .kbd { display: none; }
    .brand span { display: none; }
    .crumbs .nav { padding: 0 var(--sp-1); }
    /* Only the project name: the brand already leads back to the projects. */
    .crumbs:has(~ .tabs) .home { display: none; }
    .pair { display: none; }
    .controls { gap: var(--sp-2); }
  }
  /* The bar's icons stay on one row down to a 390 px phone. */
  @media (max-width: 440px) {
    .top { gap: var(--sp-1); }
    .controls { gap: var(--sp-1); }
    .crumbs.menubar { gap: 2px; }
  }
</style>
