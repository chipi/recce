<script lang="ts">
  // This computer's own server and node in one line, with what can be done about it.
  import { computerWords } from './programs.ts';
  import { askComputer, computer } from './programs.svelte.ts';

  /** `offer`: whether to offer that this computer computes too, where another server does. */
  let { offer = false }: { offer?: boolean } = $props();
  const said = $derived(computerWords(computer.view));
  let error = $state('');

  async function ask(action: 'retry' | 'enable') {
    error = '';
    try {
      await askComputer(action);
    } catch (e) {
      error = (e as Error).message;
    }
  }
</script>

{#if said && (said.action !== 'enable' || offer)}
  <div class="computer">
    <p class={['note', said.tone]} role={said.tone === 'err' ? 'alert' : 'status'}>{said.text}</p>
    {#if said.action}
      <button type="button" class="btn small" onclick={() => ask(said.action!)}>{said.action === 'retry' ? 'Try again' : 'This computer also computes'}</button>
    {/if}
    {#if error}<p class="note err">{error}</p>{/if}
  </div>
{/if}

<style>
  .computer { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-3); min-width: 0; }
  p { margin: 0; min-width: 0; overflow-wrap: anywhere; }
  .info { color: var(--text); }
  .warn { color: var(--warn-ink); }
  .err { color: var(--error-ink); }
</style>
