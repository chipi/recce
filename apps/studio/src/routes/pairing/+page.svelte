<script lang="ts">
  import { api, type PairingStart } from '#lib/api.ts';
  import { onDestroy } from 'svelte';
  import Icon from '#lib/Icon.svelte';
  import PairedPhones from '#lib/PairedPhones.svelte';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import Copy from 'phosphor-svelte/lib/CopyIcon';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import ArrowClockwise from 'phosphor-svelte/lib/ArrowClockwiseIcon';

  let pairing = $state<PairingStart | null>(null);
  let error = $state('');
  let busy = $state(false);
  let left = $state(0);
  let copied = $state<string | null>(null);
  let qr = $state<string | null>(null);
  let qrError = $state('');
  let destroyed = false;
  let timer: ReturnType<typeof setInterval> | undefined;

  async function start() {
    busy = true;
    error = '';
    try {
      pairing = await api.pairingStart();
      // /pairing/qr shows the code just started: it is the newest live one.
      qrError = '';
      const blob = await api.pairingQr().catch((e: Error) => {
        qrError = e.message;
        return null;
      });
      if (qr) URL.revokeObjectURL(qr);
      qr = blob && !destroyed ? URL.createObjectURL(blob) : null;
      if (destroyed) return;
      left = pairing.expires_in_s;
      clearInterval(timer);
      timer = setInterval(() => (left = Math.max(0, left - 1)), 1000);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      copied = text;
      setTimeout(() => (copied = null), 1500);
    } catch {
      /* clipboard refused: the address stays selectable */
    }
  }
  onDestroy(() => {
    destroyed = true;
    clearInterval(timer);
    if (qr) URL.revokeObjectURL(qr);
  });
  const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  const share = $derived(pairing ? left / pairing.expires_in_s : 0);
</script>

<section class="wrap">
  <header>
    <h1>Pair a phone</h1>
    <p class="note">The capture app sends each photograph to this Studio as it is taken. Pairing gives the phone its own token, once.</p>
  </header>

  <div class="panel">
    <ol class="steps">
      <li><span><b>Start pairing here.</b> The code works once and expires after five minutes.</span></li>
      <li><span><b>Open the capture app</b> on the phone, on the same network, and choose Pair.</span></li>
      <li><span><b>Scan the QR code.</b> It carries the code, the addresses and the certificate pin. Without a camera, type the code and one of the addresses.</span></li>
    </ol>

    {#if pairing}
      <div class="code-box" aria-live="polite">
        <span class="label">Pairing code</span>
        <div class="scan">
          {#if qrError}<p class="err" role="alert">The QR code did not load: {qrError}. Type the code and an address instead.</p>{:else if qr}<img class={['qr', left === 0 && 'expired']} src={qr} alt="QR code that pairs the phone with {pairing.studio_name ?? 'this Studio'}" />{/if}
          <span class={['code mono', left === 0 && 'expired']}>{pairing.code.slice(0, 3)}<span class="gap"></span>{pairing.code.slice(3)}</span>
        </div>
        <div class="timer">
          <div class="bar"><i style:width="{share * 100}%"></i></div>
          {#if left > 0}<span class="dim">Expires in <span class="mono">{mmss(left)}</span></span>{:else}<span class="err">The code expired. Start again.</span>{/if}
        </div>
        <span class="label">Studio addresses</span>
        <ul class="addr">
          {#each pairing.addresses as a (a)}
            <li>
              <span class="mono">{a}</span>
              <button class="iconbtn" onclick={() => copy(a)} aria-label="Copy {a}"><Icon of={copied === a ? Check : Copy} on={copied === a} /></button>
            </li>
          {/each}
        </ul>
        {#if pairing.fingerprint}<p class="note">Certificate pin <span class="mono">{pairing.fingerprint}</span>: the phone pins this key.</p>{/if}
      </div>
    {:else}
      <div class="code-box idle">
        <Icon of={DeviceMobile} size={48} />
        <p class="note">No code yet.</p>
      </div>
    {/if}

    <div class="acts">
      <button class="btn primary" onclick={start} disabled={busy}>
        {#if pairing}<Icon of={ArrowClockwise} />New code{:else}<Icon of={DeviceMobile} />Start pairing{/if}
      </button>
    </div>
    {#if error}<p class="err" role="alert">Pairing did not start: {error}</p>{/if}
  </div>

  <PairedPhones waiting={left > 0} />
</section>

<style>
  .wrap { max-width: 880px; margin: 0 auto; padding: var(--sp-8) var(--sp-4); display: grid; gap: var(--sp-6); }
  header { display: grid; gap: var(--sp-2); }
  h1 { font-size: var(--fs-2xl); }
  .panel {
    display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr); gap: var(--sp-6); padding: var(--sp-6);
    background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3);
  }
  .steps { margin: 0; padding: 0; list-style: none; display: grid; gap: var(--sp-4); counter-reset: step; align-content: start; }
  .steps li { display: grid; grid-template-columns: 24px minmax(0, 1fr); gap: var(--sp-3); counter-increment: step; color: var(--text-dim); line-height: 1.5; }
  .steps li::before {
    content: counter(step); width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center;
    font: 500 var(--fs-xs) var(--mono); background: var(--bg-field); border: 1px solid var(--border-strong); color: var(--text);
  }
  .steps b { color: var(--text); font-weight: 500; }
  .code-box {
    display: grid; gap: var(--sp-3); align-content: start; padding: var(--sp-5); min-width: 0;
    background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3);
  }
  .code-box.idle { place-items: center; color: var(--text-faint); min-height: 220px; align-content: center; }
  .label { font-size: var(--fs-xs); font-weight: 600; color: var(--text-faint); text-transform: uppercase; letter-spacing: .08em; }
  .code { font-size: clamp(48px, 9vw, 80px); line-height: 1.05; letter-spacing: .12em; font-weight: 500; color: var(--accent-ink); }
  .scan { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-5); }
  .qr { width: 168px; height: 168px; background: #fff; border-radius: var(--r-2); padding: var(--sp-2); }
  .qr.expired { opacity: .25; }
  .code .gap { display: inline-block; width: .35em; }
  .code.expired { color: var(--text-faint); text-decoration: line-through; text-decoration-thickness: 2px; }
  .timer { display: grid; gap: var(--sp-2); margin-bottom: var(--sp-3); }
  .bar { height: 4px; border-radius: 2px; background: var(--bg-field); overflow: hidden; }
  .bar i { display: block; height: 100%; background: var(--accent); transition: width 1s linear; }
  .addr { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-1); }
  .addr li { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-2); font-size: var(--fs-lg); }
  .addr .mono { font-size: var(--fs-lg); overflow-wrap: anywhere; }
  .acts { grid-column: 1 / -1; display: flex; justify-content: flex-end; }
  .panel > .err { grid-column: 1 / -1; }
  @media (max-width: 700px) {
    .panel { grid-template-columns: minmax(0, 1fr); padding: var(--sp-4); }
    .acts .btn { width: 100%; }
  }
</style>
