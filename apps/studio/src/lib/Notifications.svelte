<script lang="ts">
  // The bell: what happened while you were elsewhere (jobs done or failed, nodes offline or back).
  // Kept by the Studio, so another browser sees the same list; read here, read everywhere.
  import { onMount } from 'svelte';
  import { api, type Notice } from './api.ts';
  import Icon from './Icon.svelte';
  import Bell from 'phosphor-svelte/lib/BellIcon';

  let open = $state(false);
  let items = $state<Notice[]>([]);
  let unread = $state(0);

  async function refresh() {
    try {
      const got = await api.notices();
      items = got.notices;
      unread = got.unread;
    } catch {
      /* the next tick tries again */
    }
  }
  onMount(() => {
    void refresh();
    const t = setInterval(refresh, 10000);
    return () => clearInterval(t);
  });
  async function readAll() {
    const got = await api.readNotices();
    unread = got.unread;
    items = items.map((n) => ({ ...n, read: true }));
  }
  function when(at: number) {
    const s = Date.now() / 1000 - at;
    return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : new Date(at * 1000).toLocaleDateString();
  }
</script>

<div class="wrap">
  <button class="iconbtn" onclick={() => (open = !open)} aria-expanded={open} aria-label={unread ? `${unread} unread notifications` : 'Notifications'} title="Notifications">
    <Icon of={Bell} on={unread > 0} />{#if unread}<span class="badge mono">{unread > 99 ? '99+' : unread}</span>{/if}
  </button>
  {#if open}
    <div class="pop" role="dialog" aria-label="Notifications">
      <div class="head"><b>Notifications</b>{#if unread}<button class="btn small" onclick={readAll}>Mark all read</button>{/if}</div>
      {#each items as n (n.id)}
        <a class={['item', n.level, !n.read && 'unread']} href={n.link || undefined} onclick={() => (open = false)}>
          <span class="dot"></span>
          <span class="text"><b>{n.title}</b>{#if n.detail}<span class="detail">{n.detail}</span>{/if}</span>
          <span class="when faint">{when(n.at)}</span>
        </a>
      {:else}
        <p class="note">Nothing yet. Finished and failed full passes, and render nodes going offline, show here.</p>
      {/each}
    </div>
  {/if}
</div>

<style>
  .wrap { position: relative; }
  .badge { position: absolute; top: 2px; right: 2px; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px; background: var(--button); color: var(--on-button); font-size: 10px; line-height: 16px; text-align: center; }
  .pop { position: absolute; right: 0; top: calc(100% + 6px); width: min(380px, calc(100vw - 32px)); max-height: 70vh; overflow: auto; background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3); box-shadow: var(--shadow-pop); padding: var(--sp-2); z-index: 50; }
  .head { display: flex; justify-content: space-between; align-items: center; padding: var(--sp-2); }
  .item { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto; gap: var(--sp-2); align-items: start; padding: var(--sp-2); border-radius: var(--r-2); color: var(--text); text-decoration: none; }
  .item:hover { background: var(--bg-hover); text-decoration: none; }
  .dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 6px; background: var(--text-faint); }
  .item.success .dot { background: var(--truth); }
  .item.warning .dot { background: var(--warn); }
  .item.error .dot { background: var(--error); }
  .item:not(.unread) b { font-weight: 500; color: var(--text-dim); }
  .text { display: grid; gap: 2px; min-width: 0; font-size: 13px; }
  .detail { color: var(--text-dim); font-size: 12px; overflow-wrap: anywhere; }
  .when { font-size: 11px; white-space: nowrap; }
  .note { padding: var(--sp-2); }
</style>
