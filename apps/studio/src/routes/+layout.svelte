<script lang="ts">
  import '../app.css';
  import { token } from '#lib/api.ts';
  let { children } = $props();
  let draft = $state('');
  let editing = $state(false);
</script>

<div class="shell">
  <header class="topbar">
    <a class="brand" href="/"><i></i>Recce Studio</a>
    <nav class="crumbs">
      <a href="/">Projects</a>
      <a href="/pairing">Pair a phone</a>
    </nav>
    <div class="spacer"></div>
    {#if editing}
      <form
        class="tok"
        onsubmit={(e) => {
          e.preventDefault();
          token.set(draft.trim());
          editing = false;
        }}
      >
        <input class="field mono" type="password" placeholder="paste a Studio token" bind:value={draft} aria-label="Studio token" />
        <button class="btn primary" type="submit">Save</button>
        <button class="btn" type="button" onclick={() => (editing = false)}>Cancel</button>
      </form>
    {:else}
      <span class={['chip', $token ? 'ok' : 'warn']}>{$token ? 'Token set' : 'No token'}</span>
      <button class="btn" onclick={() => { draft = $token; editing = true; }}>Dev login</button>
    {/if}
  </header>
  <main>{@render children()}</main>
</div>

<style>
  .shell { display: grid; grid-template-rows: 48px minmax(0, 1fr); height: 100vh; }
  main { min-height: 0; overflow: auto; }
  .tok { display: flex; gap: var(--sp-2); align-items: center; }
  .tok input { width: 260px; }
  /* A phone: the bar wraps instead of squeezing every word onto two lines. */
  @media (max-width: 600px) {
    .shell { grid-template-rows: auto minmax(0, 1fr); }
    .topbar { flex-wrap: wrap; height: auto; row-gap: var(--sp-2); padding-block: var(--sp-2); }
    .topbar :global(a), .topbar :global(.btn), .topbar :global(.chip) { white-space: nowrap; }
    .tok input { width: 100%; }
  }
</style>
