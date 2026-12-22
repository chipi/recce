<script lang="ts">
  import { api, type PairingStart } from '#lib/api.ts';
  import { onDestroy } from 'svelte';

  let pairing = $state<PairingStart | null>(null);
  let error = $state('');
  let busy = $state(false);
  let left = $state(0);
  let timer: ReturnType<typeof setInterval> | undefined;

  async function start() {
    busy = true;
    error = '';
    try {
      pairing = await api.pairingStart();
      left = pairing.expires_in_s;
      clearInterval(timer);
      timer = setInterval(() => (left = Math.max(0, left - 1)), 1000);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  onDestroy(() => clearInterval(timer));
  const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
</script>

<section class="wrap">
  <h1>Pair a phone</h1>
  <p class="dim">
    Start pairing, then enter the code in the capture app. The code works once and expires after five minutes.
  </p>
  <button class="btn primary" onclick={start} disabled={busy}>{pairing ? 'New code' : 'Start pairing'}</button>
  {#if error}<p class="err">{error}</p>{/if}

  {#if pairing}
    <div class="card">
      <div class="label">Pairing code</div>
      <div class="code mono" aria-live="polite">{pairing.code}</div>
      <div class="dim">
        {#if left > 0}Expires in <span class="mono">{mmss(left)}</span>{:else}<span class="err">The code expired. Start again.</span>{/if}
      </div>
      <div class="label addr">Studio addresses</div>
      <ul>
        {#each pairing.addresses as a}<li class="mono">{a}</li>{/each}
      </ul>
    </div>
  {/if}
</section>

<style>
  .wrap { max-width: 760px; margin: var(--sp-8) auto; padding: 0 var(--sp-4); display: grid; gap: var(--sp-4); justify-items: start; }
  h1 { font-size: var(--fs-2xl); }
  .card { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); padding: var(--sp-6); width: 100%; }
  .label { font-size: var(--fs-xs); color: var(--text-faint); text-transform: uppercase; letter-spacing: .08em; }
  .code { font-size: 96px; line-height: 1.1; letter-spacing: .18em; font-weight: 500; color: var(--accent-ink); margin: var(--sp-2) 0; }
  .addr { margin-top: var(--sp-6); }
  ul { list-style: none; padding: 0; margin: var(--sp-2) 0 0; display: grid; gap: var(--sp-2); }
  li { font-size: var(--fs-2xl); }
</style>
