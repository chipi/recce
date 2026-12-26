<script lang="ts">
  // Which of this Studio's addresses the iPhone app can use, and which one to give it.
  import { api, ApiError, type PhoneReach } from './api.ts';
  import { auth } from './auth.svelte.ts';
  import { addressMark, otherAddresses } from './phones.ts';
  import CopyButton from './CopyButton.svelte';
  import Icon from './Icon.svelte';
  import Banner from './ui/Banner.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import XCircle from 'phosphor-svelte/lib/XCircleIcon';
  import Question from 'phosphor-svelte/lib/QuestionIcon';

  let { onswitched }: { onswitched?: () => void } = $props();

  const desktop = window.recceDesktop;
  let switching = $state(false);
  let refused = $state('');
  let asked = $state(0);

  async function switchOn() {
    switching = true;
    refused = '';
    try {
      const now = await desktop!.phones(true);
      refused = now.problem ?? '';
      // The service was restarted: a code started before it is gone.
      if (now.listening) onswitched?.();
    } catch (e) {
      refused = (e as Error).message;
    } finally {
      switching = false;
      asked += 1;
    }
  }

  let reach = $state<PhoneReach | null>(null);
  let notOwner = $state(false);
  let error = $state('');

  $effect(() => {
    void auth.token;
    void asked;
    const ctrl = new AbortController();
    api
      .pairingAddresses(ctrl.signal)
      .then((r) => ((reach = r), (notOwner = false), (error = '')))
      .catch((e) => {
        if (ctrl.signal.aborted) return;
        notOwner = (e as ApiError).status === 403;
        error = notOwner ? '' : `The addresses did not load: ${(e as Error).message}`;
      });
    return () => ctrl.abort();
  });
</script>

<section id="addresses" aria-labelledby="addresses-title">
  <h2 id="addresses-title">Which address the phone uses</h2>
  <p class="note">The iPhone only trusts the Studio's own certificate on a home network or over Tailscale. A certificate of your own
    also covers its public name.</p>
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  {#if reach}
    {#each reach.warnings ?? [] as w (w)}
      <Banner tone="warn">{w}</Banner>
    {/each}
    {#each reach.blockers as b (b.id)}
      <Banner tone="warn">{b.text}</Banner>
      {#if b.id === 'loopback' && desktop?.phones}
        <button class="btn primary switch" disabled={switching} onclick={switchOn}>Let phones reach this Studio</button>
        {#if refused}<p class="err" role="alert">{refused}</p>{/if}
      {/if}
    {/each}
    {#if reach.recommended}
      <div class="box best" data-copyscope>
        <span class="label">Use this one</span>
        <span class="line"><span class="mono url" data-copy>{reach.recommended.url}</span><CopyButton text={reach.recommended.url} label="Copy {reach.recommended.url}" /></span>
        <span class="note">{reach.recommended.why}</span>
      </div>
    {:else if !reach.blockers.length && reach.addresses.some((a) => a.untried)}
      <Banner tone="warn">No address of this Studio is known to work on an iPhone: those below marked “not tried” have never been tried on one.</Banner>
    {:else if !reach.blockers.length}
      <Banner tone="warn">None of this Studio's addresses works on an iPhone. Connect this computer to a home network or to Tailscale, then start the Studio again.</Banner>
    {/if}
    {#if otherAddresses(reach).length}
      <ul class="box">
        {#each otherAddresses(reach) as a (a.url)}
          <li class={[!a.works && 'no']}>
            <Icon of={!a.works ? XCircle : a.untried ? Question : CheckCircle} size={18} />
            <div class="who">
              <span class="mono">{a.url}</span>
              <span class="note">{addressMark(a, reach)}. {a.reason}</span>
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  {:else if notOwner}
    <p class="note">The Studio's own token lists its addresses.</p>
  {:else if !error}
    <p class="note">Checking…</p>
  {/if}
</section>

<style>
  section { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-3); scroll-margin-top: var(--sp-4); }
  h2 { font-size: var(--fs-xl); }
  .note { color: var(--text-dim); margin: 0; }
  .switch { justify-self: start; }
  .box { background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3); }
  .best { display: grid; gap: var(--sp-2); padding: var(--sp-4); border-color: var(--border-strong); }
  .label { font-size: var(--fs-xs); font-weight: 600; color: var(--text-faint); text-transform: uppercase; letter-spacing: .08em; }
  .line { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-2); }
  .url { font-size: var(--fs-xl); color: var(--accent-ink); overflow-wrap: anywhere; min-width: 0; }
  ul { list-style: none; margin: 0; padding: 0; }
  li { display: flex; align-items: start; gap: var(--sp-3); padding: var(--sp-3) var(--sp-4); border-top: 1px solid var(--border); }
  li:first-child { border-top: 0; }
  li.no { color: var(--warn-ink); }
  .who { display: grid; gap: var(--sp-1); min-width: 0; overflow-wrap: anywhere; color: var(--text); }
</style>
