<script lang="ts">
  // A member's own use of a server this month, and why its tasks wait, in the server's words.
  import { onMount } from 'svelte';
  import { monthStart, standingLines, sumsWords, type StandingTask, type Sums } from './usage.ts';
  import { usageApi } from './usageApi.ts';
  import Icon from './Icon.svelte';
  import Hourglass from 'phosphor-svelte/lib/HourglassMediumIcon';

  let { server, queue }: { server: string; queue: StandingTask[] } = $props();

  let used = $state<Sums | null>(null);

  async function load() {
    try {
      used = (await usageApi.usage(server, 'member', monthStart())).totals;
    } catch {
      // A server from before usage records: nothing to say.
      used = null;
    }
  }
  onMount(() => {
    void load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  });
</script>

{#if used}<p class="use"><b>Your use this month</b> <span>{sumsWords(used)}</span></p>{/if}
{#each standingLines(queue) as line (line)}<p class="standing" role="status"><Icon of={Hourglass} />{line}</p>{/each}

<style>
  p { margin: 0; font-size: var(--fs-sm); overflow-wrap: anywhere; }
  .use { display: flex; flex-wrap: wrap; gap: var(--sp-1) var(--sp-3); }
  .use span { color: var(--text-dim); }
  .standing { display: flex; align-items: center; gap: var(--sp-2); color: var(--warn-ink); }
</style>
