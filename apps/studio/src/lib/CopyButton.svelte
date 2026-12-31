<script lang="ts">
  // Copies a line and says what happened. Where the browser gives no clipboard, the line marked
  // `data-copy` in the same `data-copyscope` is selected instead.
  import Icon from './Icon.svelte';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import Copy from 'phosphor-svelte/lib/CopyIcon';
  import { COPY_WORDS, copyText, selectText, type Copied } from './clipboard.ts';

  let { text, label = '', words = 'Copy' }: { text: string; label?: string; words?: string } = $props();
  let copied = $state<Copied | null>(null);
  let button = $state<HTMLButtonElement>();

  async function copy() {
    copied = await copyText(text, () => selectText(button?.closest('[data-copyscope]')?.querySelector('[data-copy]')));
    setTimeout(() => (copied = null), 4000);
  }
</script>

<!-- Named: the icon alone, with `label` for a screen reader and the pointer. -->
<button type="button" bind:this={button} class={label ? 'iconbtn' : 'btn small'} onclick={copy} aria-label={label || undefined} title={label || undefined}>
  <Icon of={copied === 'copied' ? Check : Copy} on={copied === 'copied'} />{#if !label}{copied === 'copied' ? COPY_WORDS.copied : words}{/if}
</button>
<span class="note" role="status">{copied === 'select' ? COPY_WORDS.select : copied && label ? COPY_WORDS.copied : ''}</span>

<style>
  span:empty { display: none; }
</style>
