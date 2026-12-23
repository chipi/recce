<script lang="ts">
  import '@fontsource/ibm-plex-sans/400.css';
  import '@fontsource/ibm-plex-sans/500.css';
  import '@fontsource/ibm-plex-sans/600.css';
  import '@fontsource/ibm-plex-mono/400.css';
  import '@fontsource/ibm-plex-mono/500.css';
  import '@fontsource/ibm-plex-serif/400.css';
  import '../app.css';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { token } from '#lib/api.ts';
  import { frame, theme, setTheme, type Command } from '#lib/frame.svelte.ts';
  import Icon from '#lib/Icon.svelte';
  import MagnifyingGlass from 'phosphor-svelte/lib/MagnifyingGlassIcon';
  import Sun from 'phosphor-svelte/lib/SunIcon';
  import Moon from 'phosphor-svelte/lib/MoonIcon';
  import Key from 'phosphor-svelte/lib/KeyIcon';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import Folders from 'phosphor-svelte/lib/FoldersIcon';
  import CaretRight from 'phosphor-svelte/lib/CaretRightIcon';

  let { children } = $props();
  let draft = $state('');
  let tokenOpen = $state(false);
  let paletteOpen = $state(false);
  let query = $state('');
  let active = $state(0);
  let paletteInput = $state<HTMLInputElement>();

  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);

  const globalCommands: Command[] = [
    { id: 'projects', label: 'Go to projects', run: () => goto('/') },
    { id: 'pair', label: 'Pair a phone', run: () => goto('/pairing') },
    { id: 'theme', label: 'Switch to the other theme', hint: 'light, dark', run: () => setTheme(theme.value === 'dark' ? 'light' : 'dark') },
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
    draft = $token;
    tokenOpen = true;
  }

  function onKey(e: KeyboardEvent) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      if (paletteOpen) paletteOpen = false;
      else openPalette();
      return;
    }
    if (e.key === 'Escape') {
      paletteOpen = false;
      tokenOpen = false;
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
  const onProject = $derived(page.url.pathname.startsWith('/projects/'));
</script>

<svelte:window onkeydown={onKey} />

<div class="shell">
  <header class="top">
    <a class="brand" href="/" aria-label="Recce Studio, projects"><i></i><span>Recce</span></a>
    <nav class="crumbs" aria-label="Where you are">
      {#if frame.crumbs.length}
        {#each frame.crumbs as c, i (i)}
          {#if i}<span class={["sep", i > 1 && "more"]}><Icon of={CaretRight} size={12} /></span>{/if}
          {#if c.href}<a href={c.href} class={[c.mono && "mono", i !== 1 && "more"]}>{c.label}</a>{:else}<b class={[c.mono && "mono", i !== 1 && "more"]}>{c.label}</b>{/if}
        {/each}
      {:else}
        <a href="/" class={['nav', page.url.pathname === '/' && 'on']}><Icon of={Folders} on={page.url.pathname === '/'} />Projects</a>
        <a href="/pairing" class={['nav', page.url.pathname === '/pairing' && 'on']}><Icon of={DeviceMobile} on={page.url.pathname === '/pairing'} />Pair a phone</a>
      {/if}
    </nav>
    {#if frame.chips}<div class="chips">{@render frame.chips()}</div>{/if}
    <div class="grow"></div>
    <button class="iconbtn search" onclick={openPalette} aria-label="Commands">
      <Icon of={MagnifyingGlass} /><span class="label">Commands</span><span class="kbd">{isMac ? '⌘K' : 'Ctrl K'}</span>
    </button>
    {#if onProject}
      <a class="iconbtn pair" href="/pairing" aria-label="Pair a phone" title="Pair a phone"><Icon of={DeviceMobile} /></a>
    {/if}
    <button
      class="iconbtn"
      onclick={() => setTheme(theme.value === 'dark' ? 'light' : 'dark')}
      aria-label={theme.value === 'dark' ? 'Switch to the light theme' : 'Switch to the dark theme'}
      title={theme.value === 'dark' ? 'Light theme' : 'Dark theme'}
    >
      <Icon of={theme.value === 'dark' ? Sun : Moon} />
    </button>
    <div class="tokwrap">
      <button
        class={['iconbtn', !$token && 'warn']}
        onclick={() => (tokenOpen ? (tokenOpen = false) : openToken())}
        aria-expanded={tokenOpen}
        aria-label={$token ? 'Studio token set' : 'No Studio token'}
        title={$token ? 'Studio token set' : 'No Studio token'}
      >
        <Icon of={Key} on={!!$token} />
      </button>
      {#if tokenOpen}
        <form
          class="pop"
          onsubmit={(e) => {
            e.preventDefault();
            token.set(draft.trim());
            tokenOpen = false;
          }}
        >
          <label class="field">Studio token
            <!-- svelte-ignore a11y_autofocus -->
            <input class="input mono" type="password" placeholder="paste a token" bind:value={draft} autofocus />
          </label>
          <p class="note">Until the Studio window gets its own token from the engine, paste one here. It stays in this browser.</p>
          <div class="acts">
            <button class="btn small" type="button" onclick={() => (tokenOpen = false)}>Cancel</button>
            <button class="btn small primary" type="submit">Save</button>
          </div>
        </form>
      {/if}
    </div>
  </header>
  <main>{@render children()}</main>
</div>

{#if paletteOpen}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="palette" onclick={(e) => e.target === e.currentTarget && (paletteOpen = false)}>
    <div class="box" role="dialog" aria-label="Commands">
      <input
        bind:this={paletteInput}
        bind:value={query}
        oninput={() => (active = 0)}
        onkeydown={onPaletteKey}
        placeholder="Type a command"
        aria-label="Command"
      />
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
      <div class="foot">The same verbs as <span class="mono">recon</span> on the command line. Arrow keys choose, Enter runs, Esc closes.</div>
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
  .crumbs { display: flex; gap: var(--sp-2); align-items: center; color: var(--text-dim); white-space: nowrap; overflow: hidden; min-width: 0; flex: 0 1 auto; }
  .crumbs a { color: var(--text-dim); }
  .crumbs a:hover { color: var(--text); text-decoration: none; }
  .crumbs b { color: var(--text); font-weight: 500; overflow: hidden; text-overflow: ellipsis; }
  .crumbs .sep { color: var(--text-faint); display: inline-flex; }
  .crumbs .nav { display: inline-flex; align-items: center; gap: var(--sp-1); height: 28px; padding: 0 var(--sp-2); border-radius: var(--r-2); }
  .crumbs .nav:hover { background: var(--bg-hover); }
  .crumbs .nav.on { color: var(--text); background: var(--bg-field); }
  .chips { display: flex; gap: var(--sp-2); align-items: center; min-width: 0; overflow: hidden; }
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

  @media (max-width: 1100px) {
    .search .label { display: none; }
  }
  @media (max-width: 700px) {
    .top { gap: var(--sp-2); padding: 0 var(--sp-3); }
    .chips { display: none; }
    .search .kbd { display: none; }
    .brand span { display: none; }
    .crumbs .nav { padding: 0 var(--sp-1); }
    /* Only the project name: the brand already leads back to the projects. */
    .crumbs .more, .crumbs .sep { display: none; }
    .pair { display: none; }
  }
</style>
