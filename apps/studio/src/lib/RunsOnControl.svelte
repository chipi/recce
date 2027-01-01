<script lang="ts">
  // "Runs on" in a confirm step; nothing where there is one computer and nothing to say.
  import { api } from './api.ts';
  import { AUTOMATIC, choiceToSend, notes, optionLabel, type RunsOn } from './runsOn.ts';

  let {
    project,
    add,
    choice = $bindable(),
    shown = $bindable(false)
  }: { project: string; add?: string; choice?: string; shown?: boolean } = $props();
  let found = $state.raw<RunsOn | null>(null);
  let value = $state(AUTOMATIC);
  $effect(() => {
    const step = add;
    found = null;
    void api
      .runsOn(project, step)
      .then((r) => ((found = r), (value = r.chosen)))
      .catch(() => (found = null));
  });
  $effect(() => {
    choice = choiceToSend(found, value);
    shown = !!found?.options.length;
  });
</script>

{#if found?.options.length}
  <label class="field"
    >Runs on
    <select class="input" bind:value>
      <option value={AUTOMATIC}>Automatic</option>
      {#each found.options as o (o.key)}<option value={o.key}>{optionLabel(o)}</option>{/each}
    </select>
  </label>
{/if}
{#if found}
  {#each notes(found, value) as said (said)}<p class="note said">{said}</p>{/each}
{/if}

<style>
  .said { white-space: pre-line; margin: var(--sp-1) 0 0; }
</style>
