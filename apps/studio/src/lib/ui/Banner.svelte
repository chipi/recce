<script lang="ts">
  // An error or warning in words, with the next action (RC-05 section 8: never only a code).
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  import WarningCircle from 'phosphor-svelte/lib/WarningCircleIcon';
  import Info from 'phosphor-svelte/lib/InfoIcon';
  import X from 'phosphor-svelte/lib/XIcon';
  import { detailsOf } from '../errors.ts';
  let {
    tone = 'err',
    children,
    action,
    ondismiss,
    floating = false
  }: { tone?: 'err' | 'warn' | 'info'; children: Snippet; action?: Snippet; ondismiss?: () => void; floating?: boolean } = $props();

  // Read from what is shown, so that no page has to hand the raw answer along with its words.
  let body = $state<HTMLElement>();
  let details = $state('');
  $effect(() => {
    if (!body || tone === 'info') return;
    const read = () => (details = detailsOf(body!.querySelector('.words')?.textContent ?? ''));
    read();
    const watch = new MutationObserver(read);
    watch.observe(body, { subtree: true, childList: true, characterData: true });
    return () => watch.disconnect();
  });
</script>

<div class={['banner', tone, floating && 'floating']} role={tone === 'info' ? 'status' : 'alert'}>
  <Icon of={tone === 'info' ? Info : WarningCircle} size={18} />
  <div class="body" bind:this={body}>
    <div class="words">{@render children()}</div>
    {#if details}<details><summary>Details</summary><code>{details}</code></details>{/if}
  </div>
  {#if action}{@render action()}{/if}
  {#if ondismiss}<button class="iconbtn" onclick={ondismiss} aria-label="Dismiss"><Icon of={X} /></button>{/if}
</div>

<style>
  .banner {
    display: flex; align-items: center; gap: var(--sp-3); padding: var(--sp-2) var(--sp-2) var(--sp-2) var(--sp-3);
    background: var(--bg-raised); border: 1px solid var(--border-strong); border-radius: var(--r-3);
  }
  .banner.err { border-color: var(--error-ink); color: var(--error-ink); }
  .banner.warn { border-color: var(--warn-ink); color: var(--warn-ink); }
  .banner.info { color: var(--accent-ink); }
  details { font-size: var(--fs-sm); color: var(--text-dim); }
  summary { cursor: pointer; width: fit-content; }
  code { overflow-wrap: anywhere; }
  .body { flex: 1; min-width: 0; color: var(--text); font-size: var(--fs-md); line-height: 1.45; }
  .floating {
    position: absolute; left: 50%; top: 72px; transform: translateX(-50%); z-index: 3;
    width: max-content; max-width: min(560px, calc(100% - 32px)); box-shadow: var(--shadow-pop);
  }
</style>
