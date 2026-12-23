<script lang="ts">
  // What is here when nothing is yet, and what to do first (RC-05 section 8).
  import type { Component, Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  let {
    icon,
    title,
    children,
    actions,
    overlay = false
  }: {
    icon?: Component<{ size?: number | string; weight?: 'light' | 'fill' }>;
    title: string;
    children?: Snippet;
    actions?: Snippet;
    overlay?: boolean;
  } = $props();
</script>

<div class={['empty', overlay && 'overlay']}>
  {#if icon}<Icon of={icon} size={40} />{/if}
  <h2>{title}</h2>
  {#if children}<div class="note">{@render children()}</div>{/if}
  {#if actions}<div class="acts">{@render actions()}</div>{/if}
</div>

<style>
  .empty { display: grid; justify-items: center; align-content: center; gap: var(--sp-3); text-align: center; padding: var(--sp-8) var(--sp-6); color: var(--text-dim); }
  .empty.overlay { position: absolute; inset: 0; }
  h2 { font-size: var(--fs-xl); color: var(--text); }
  .note { max-width: 46ch; display: grid; gap: var(--sp-2); }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; justify-content: center; }
</style>
