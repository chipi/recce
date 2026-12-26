<script lang="ts">
  // The code that pairs a phone, as on "Pair a phone", and who has paired.
  import { onDestroy, onMount } from 'svelte';
  import { api, type PairingStart } from '../api.ts';
  import { onlyHere } from '../setup.ts';
  import { codeAddresses } from '../phones.ts';
  import Icon from '../Icon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';

  let { done }: { done: (paired: boolean) => void } = $props();

  let pairing = $state<PairingStart | null>(null);
  let qr = $state('');
  let error = $state('');
  let phones = $state<string[]>([]);
  let left = $state(0);
  let gone = false;

  async function start() {
    error = '';
    try {
      pairing = await api.pairingStart();
      left = pairing.expires_in_s;
      const blob = await api.pairingQr();
      if (qr) URL.revokeObjectURL(qr);
      qr = gone ? '' : URL.createObjectURL(blob);
    } catch (e) {
      error = (e as Error).message;
    }
  }
  async function look() {
    try {
      phones = (await api.pairings()).pairings.map((p) => p.client_name);
    } catch {
      /* the next look says */
    }
  }
  onMount(() => {
    void start();
    void look();
    const t = setInterval(() => ((left = Math.max(0, left - 3)), void look()), 3000);
    return () => clearInterval(t);
  });
  onDestroy(() => {
    gone = true;
    if (qr) URL.revokeObjectURL(qr);
  });
</script>

<p class="note">Open the capture app on your phone, choose Pair and scan: each photograph then arrives here as you take it.</p>
{#if error}<p class="note err" role="alert">{error}</p>{/if}
{#if pairing}
  {#if left > 0}
    <div class="scan">
      {#if qr}<img src={qr} alt="QR code that pairs the phone with this Studio" />{/if}
      <div>
        <p class="code mono">{pairing.code}</p>
        {#each codeAddresses(pairing) as a (a)}<p class="mono at">{a}</p>{/each}
      </div>
    </div>
    {#if pairing.addresses.every(onlyHere)}<p class="note err">This Studio answers only on this computer. Start it with <span class="mono">--host</span> so that the phone can reach it.</p>{/if}
  {:else}
    <p class="note">The code expired. <button type="button" class="btn small" onclick={start}>New code</button></p>
  {/if}
{/if}
{#if phones.length}<p class="paired" role="status"><Icon of={CheckCircle} on />Paired: {phones.join(', ')}</p>{/if}
<div class="acts"><button type="button" class="btn primary" onclick={() => done(phones.length > 0)}>Done</button></div>

<style>
  .scan { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-5); }
  img { width: 168px; height: 168px; background: #fff; border-radius: var(--r-2); padding: var(--sp-2); }
  .code { font-size: var(--fs-2xl); letter-spacing: .12em; color: var(--accent-ink); }
  .at { overflow-wrap: anywhere; color: var(--text-dim); }
  .paired { display: flex; align-items: center; gap: var(--sp-2); overflow-wrap: anywhere; }
</style>
