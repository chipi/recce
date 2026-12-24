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
  import { auth, setToken } from '#lib/auth.svelte.ts';
  import { frame, prefs, setTheme, type Command } from '#lib/frame.svelte.ts';
  import Icon from '#lib/Icon.svelte';
  import MagnifyingGlass from 'phosphor-svelte/lib/MagnifyingGlassIcon';
  import Sun from 'phosphor-svelte/lib/SunIcon';
  import Moon from 'phosphor-svelte/lib/MoonIcon';
  import Key from 'phosphor-svelte/lib/KeyIcon';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import Folders from 'phosphor-svelte/lib/FoldersIcon';
  import Gear from 'phosphor-svelte/lib/GearIcon';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';
  import FlowArrow from 'phosphor-svelte/lib/FlowArrowIcon';
  import Notifications from '#lib/Notifications.svelte';
  import CatalogMenu from '#lib/CatalogMenu.svelte';
  import { catalogs, followCatalogs } from '#lib/catalogs.svelte.ts';
  import Banner from '#lib/ui/Banner.svelte';
  import { untrack } from 'svelte';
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

  const globalCommands: Command[] = [
    { id: 'projects', label: 'Go to projects', run: () => goto('/') },
    { id: 'pair', label: 'Pair a phone', run: () => goto('/pairing') },
    { id: 'workflows', label: 'Open workflows', run: () => goto('/workflows') },
    { id: 'settings', label: 'Open settings', run: () => goto('/settings') },
    { id: 'theme', label: 'Switch to the other theme', hint: 'light, dark', run: () => setTheme(prefs.theme === 'dark' ? 'light' : 'dark') },
    { id: 'token', label: 'Set the Studio token', run: () => openToken() }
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
    const open = catalogs.view?.open ?? '';
    const was = seenCatalog;
    seenCatalog = open;
    if (was && open && was !== open && page.url.pathname.startsWith('/projects/')) void goto('/');
  });

  $effect(() => {
    if (auth.prompt) draft = auth.token;
  });

  // Once for the whole app; again with another token.
  $effect(() => {
    void auth.token;
    return untrack(followCatalogs);
  });

  function onKey(e: KeyboardEvent) {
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

<svelte:window onkeydown={onKey} />

<div class="shell">
  <header class="top">
    <a class="brand" href="/" aria-label="Recce Studio, projects"><i></i><span>Recce</span></a>
    {#if frame.crumbs.length}<CatalogMenu />{/if}
    <nav class={['crumbs', !frame.crumbs.length && 'menubar']} aria-label="Where you are">
      {#if frame.crumbs.length}
        {#each frame.crumbs as c, i (i)}
          {#if i}<span class={['sep', i > 1 && 'more']}><Icon of={CaretRight} size={12} /></span>{/if}
          {#if c.href}<a href={c.href} class={[c.mono && 'mono', i !== 1 && 'more']}>{c.label}</a>{:else}<b class={[c.mono && 'mono', i !== 1 && 'more']}>{c.label}</b>{/if}
        {/each}
      {:else}
        {#each nav as n, i (n.href)}
          <a href={n.href} class={['nav', path === n.href && 'on']} aria-current={path === n.href ? 'page' : undefined}><Icon of={n.icon} on={path === n.href} /><span class="navlabel">{n.label}</span></a>
          {#if i === 0}<CatalogMenu />{/if}
        {/each}
      {/if}
    </nav>
    {#if frame.tabs.length}
      <nav class="tabs" aria-label="Project pages">
        {#each frame.tabs as t (t.href)}<a href={t.href} class={[t.on && 'on']} aria-current={t.on ? 'page' : undefined} title={t.label}>{#if t.icon}<Icon of={tabIcons[t.icon]} size={14} on={t.on} />{/if}<span class="tablabel">{t.label}</span></a>{/each}
      </nav>
    {/if}
    {#if frame.chips.length}
      <div class="chips">
        {#each frame.chips as c (c.label)}
          <span class={['chip', c.tone]} title={c.title}>{c.label} <b class={[c.text && 'text']}>{c.value}</b></span>
        {/each}
      </div>
    {/if}
    <div class="grow"></div>
    <button class="iconbtn search" onclick={openPalette} aria-label="Commands">
      <Icon of={MagnifyingGlass} /><span class="label">Commands</span><span class="kbd">{isMac ? '⌘K' : 'Ctrl K'}</span>
    </button>
    {#if frame.crumbs.length}
      <a class="iconbtn pair" href="/pairing" aria-label="Pair a phone" title="Pair a phone"><Icon of={DeviceMobile} /></a>
    {/if}
    <Notifications />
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
        aria-label={auth.refused ? 'The Studio refused the token' : auth.token ? 'Studio token set' : 'No Studio token'}
        title={auth.refused ? 'The Studio refused the token' : auth.token ? 'Studio token set' : 'No Studio token'}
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
          <label class="field">Studio token
            <!-- svelte-ignore a11y_autofocus -->
            <input class="input mono" type="password" placeholder="paste a token" bind:value={draft} autofocus />
          </label>
          {#if auth.refused}
            <p class="note err">The Studio refused the token it was given. Paste the one the engine printed when it started.</p>
          {:else}
            <p class="note">Until the Studio window gets its own token from the engine, paste one here. It stays in this browser.</p>
          {/if}
          <div class="acts">
            <button class="btn small" type="button" onclick={() => (auth.prompt = false)}>Cancel</button>
            <button class="btn small primary" type="submit">Save</button>
          </div>
        </form>
      {/if}
    </div>
  </header>
  <main>{@render children()}</main>
  {#if catalogs.refused}
    <Banner floating ondismiss={() => (catalogs.refused = '')}>{catalogs.refused}</Banner>
  {/if}
</div>

{#if paletteOpen}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="palette" onclick={(e) => e.target === e.currentTarget && (paletteOpen = false)}>
    <div class="box" role="dialog" aria-label="Commands">
      <input bind:this={paletteInput} bind:value={query} oninput={() => (active = 0)} onkeydown={onPaletteKey} placeholder="Type a command" aria-label="Command" />
      <ul role="listbox">
        {#each shown as c, i (c.id)}
          <!-- svelte-ignore a11y_click_events_have_key_events -->
          <li role="option" aria-selected={i === active} class={[i === active && 'act']} onclick={() => runCommand(c)} onmousemove={() => (active = i)}>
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
  .shell { display: grid; grid-template-rows: 48px minmax(0, 1fr); height: 100dvh; }
  main { min-height: 0; overflow: auto; }
  .top {
    display: flex; align-items: center; gap: var(--sp-3); padding: 0 var(--sp-4); min-width: 0;
    background: var(--bg-panel); border-bottom: 1px solid var(--border); position: relative; z-index: 5;
  }
  .brand { display: flex; align-items: center; gap: var(--sp-2); font-weight: 600; letter-spacing: .02em; color: var(--text); flex: none; }
  .brand:hover { text-decoration: none; }
  .brand i {
    width: 14px; height: 14px; border-radius: var(--r-1); display: block;
    background: conic-gradient(from 210deg, var(--accent), var(--new), var(--truth), var(--accent));
  }
  .crumbs { display: flex; gap: var(--sp-2); align-items: center; color: var(--text-dim); white-space: nowrap; overflow: hidden; min-width: 0; flex: 0 0 auto; max-width: 34vw; }
  /* The five pages keep their names whole; a narrow window shows their icons. */
  .crumbs.menubar { max-width: none; flex: 0 1 auto; overflow-x: auto; }
  .crumbs a { color: var(--text-dim); }
  .crumbs a:hover { color: var(--text); text-decoration: none; }
  .crumbs b { color: var(--text); font-weight: 500; overflow: hidden; text-overflow: ellipsis; }
  /* With the project's pages beside them the crumbs give way, the name ending in dots. */
  .crumbs:has(~ .tabs) { flex-shrink: 1; }
  .crumbs:has(~ .tabs) a { overflow: hidden; text-overflow: ellipsis; }
  .crumbs .sep { color: var(--text-faint); display: inline-flex; }
  .crumbs .nav { position: relative; display: inline-flex; align-items: center; gap: var(--sp-1); height: 28px; padding: 0 var(--sp-2); border-radius: var(--r-2); }
  .crumbs .nav:hover { background: var(--bg-hover); }
  .crumbs .nav.on { color: var(--text); background: var(--bg-field); }
  .tabs { display: inline-flex; background: var(--bg-field); border: 1px solid var(--border); border-radius: var(--r-3); padding: 2px; flex: none; }
  .tabs a { position: relative; height: 24px; display: inline-flex; align-items: center; gap: var(--sp-1); padding: 0 var(--sp-3); border-radius: var(--r-2); color: var(--text-dim); transition: background var(--dur-fast), color var(--dur-fast); }
  .tabs a:hover { color: var(--text); text-decoration: none; }
  .tabs a.on { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
    /* Chips give way first: whole chips drop off the end, never half of one. */
  .chips { display: flex; flex-wrap: wrap; height: 24px; gap: var(--sp-2); align-items: center; min-width: 0; overflow: hidden; flex: 0 1000 auto; }
  .grow { flex: 1; }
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

  @media (max-width: 1400px) {
    .chips :global(.chip:nth-child(n + 3)) { display: none; }
  }
  /* The project's pages show their icons alone here; the breadcrumbs keep their room. */
  @media (max-width: 1439px) {
    .tabs ~ .search .label { display: none; }
    .tabs a { min-width: 32px; justify-content: center; padding: 0 var(--sp-2); }
    .tablabel { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  }
  @media (max-width: 1100px) {
    .search .label { display: none; }
    .chips { display: none; }
  }
  @media (max-width: 960px) {
    .navlabel { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  }
  @media (max-width: 900px) {
    .crumbs:has(~ .tabs) :is(.more, .sep) { display: none; }
    .crumbs:has(~ .tabs) { max-width: none; }
    .tabs ~ .search .kbd { display: none; }
  }
  @media (max-width: 700px) {
    .top { gap: var(--sp-2); padding: 0 var(--sp-3); }
    .search .kbd { display: none; }
    .brand span { display: none; }
    .crumbs .nav { padding: 0 var(--sp-1); }
    /* Only the project name: the brand already leads back to the projects. */
    .crumbs .more, .crumbs .sep { display: none; }
    .pair { display: none; }
    /* The project's pages take a row of their own: beside the name they do not fit. */
    .shell { grid-template-rows: auto minmax(0, 1fr); }
    .top { flex-wrap: wrap; min-height: 48px; }
    .tabs { order: 1; flex: 1 0 100%; justify-content: space-between; overflow-x: auto; margin-bottom: var(--sp-2); }
  }
  /* The bar's icons stay on one row down to a 390 px phone. */
  @media (max-width: 440px) {
    .top { gap: var(--sp-1); }
    .crumbs.menubar { gap: 2px; }
  }
</style>
