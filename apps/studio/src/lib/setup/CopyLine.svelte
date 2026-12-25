<script lang="ts">
  // A line to run in a terminal, whole, with its copy button.
  import Icon from '../Icon.svelte';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import Copy from 'phosphor-svelte/lib/CopyIcon';

  let { line }: { line: string } = $props();
  let copied = $state(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(line);
      copied = true;
      setTimeout(() => (copied = false), 2000);
    } catch {
      /* clipboard refused: the line stays selectable */
    }
  }
</script>

<div class="line">
  <pre class="mono">{line}</pre>
  <button type="button" class="btn" onclick={copy}><Icon of={copied ? Check : Copy} />{copied ? 'Copied' : 'Copy'}</button>
</div>

<style>
  .line { display: flex; gap: var(--sp-2); align-items: flex-start; flex-wrap: wrap; min-width: 0; }
  pre { flex: 1 1 16rem; min-width: 0; margin: 0; padding: var(--sp-3); background: var(--bg-field); border-radius: var(--r-2); white-space: pre-wrap; overflow-wrap: anywhere; user-select: all; }
</style>
