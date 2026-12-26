<script lang="ts">
  // A line to run in a terminal, whole, with its copy button.
  import Icon from '../Icon.svelte';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import Copy from 'phosphor-svelte/lib/CopyIcon';
  import { COPY_WORDS, copyText, selectText, type Copied } from '../clipboard.ts';

  let { line }: { line: string } = $props();
  let copied = $state<Copied | null>(null);
  let text = $state<HTMLElement>();

  async function copy() {
    copied = await copyText(line, () => selectText(text));
    setTimeout(() => (copied = null), 4000);
  }
</script>

<div class="line">
  <pre class="mono" bind:this={text}>{line}</pre>
  <button type="button" class="btn" onclick={copy}><Icon of={copied === 'copied' ? Check : Copy} />{copied === 'copied' ? COPY_WORDS.copied : 'Copy'}</button>
  {#if copied === 'select'}<span class="note" role="status">{COPY_WORDS.select}</span>{/if}
</div>

<style>
  .line { display: flex; gap: var(--sp-2); align-items: flex-start; flex-wrap: wrap; min-width: 0; }
  pre { flex: 1 1 16rem; min-width: 0; margin: 0; padding: var(--sp-3); background: var(--bg-field); border-radius: var(--r-2); white-space: pre-wrap; overflow-wrap: anywhere; user-select: all; }
</style>
