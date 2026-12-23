<script lang="ts">
  // Share links (RC-05 section 10): each link this project published on the Recce server, who it
  // is for, when it expires, how often it was opened, and removing one. New links are made here
  // too: anyone with the link, or behind a password, for a day, a week, a month or no end.
  import { onMount } from 'svelte';
  import { api, type Share } from '#lib/api.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import { when } from '#lib/stats.ts';
  import { LIFETIMES, expiryText, kindLabel, passwordProblem, viewsText, type ShareKind } from '#lib/shares.ts';
  import Page from '#lib/ui/Page.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import EmptyState from '#lib/ui/EmptyState.svelte';
  import Icon from '#lib/Icon.svelte';
  import ShareNetwork from 'phosphor-svelte/lib/ShareNetworkIcon';
  import Copy from 'phosphor-svelte/lib/CopyIcon';
  import Check from 'phosphor-svelte/lib/CheckIcon';
  import Trash from 'phosphor-svelte/lib/TrashIcon';
  import ArrowSquareOut from 'phosphor-svelte/lib/ArrowSquareOutIcon';

  const info = projectInfo();
  let shares = $state<Share[]>([]);
  let loaded = $state(false);
  let error = $state('');
  let busy = $state(false);
  let kind = $state<ShareKind>('anonymous');
  let password = $state('');
  let lifetime = $state(0);
  let confirming = $state<string | null>(null);
  let copied = $state<string | null>(null);
  const ctrl = new AbortController();

  async function load() {
    try {
      shares = await api.shares(info.id, ctrl.signal);
      error = '';
    } catch (e) {
      if (!ctrl.signal.aborted) error = `The shares did not load: ${(e as Error).message}`;
    } finally {
      loaded = true;
    }
  }
  onMount(() => {
    void load();
    return () => {
      ctrl.abort();
      clearFrame();
    };
  });
  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: `/projects/${info.id}` }, { label: 'Shares' }];
  });

  const problem = $derived(kind === 'protected' && password ? passwordProblem(password) : null);
  const canMake = $derived(!busy && (kind === 'anonymous' || (password !== '' && !problem)));

  async function make(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      await api.share(info.id, { kind, password, lifetimeDays: LIFETIMES[lifetime].days });
      password = '';
      await load();
    } catch (e) {
      error = `No share link: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }
  async function revoke(s: Share) {
    if (confirming !== s.share_id) {
      confirming = s.share_id;
      return;
    }
    confirming = null;
    try {
      await api.revokeShare(info.id, s.share_id);
      await load();
    } catch (e) {
      error = `The share was not removed: ${(e as Error).message}`;
    }
  }
  async function copy(s: Share) {
    try {
      await navigator.clipboard.writeText(s.url);
      copied = s.share_id;
      setTimeout(() => (copied = null), 1500);
    } catch {
      /* clipboard refused: the link stays selectable */
    }
  }
  const live = $derived(shares.filter((s) => !s.revoked_at));
  const removed = $derived(shares.filter((s) => s.revoked_at));
</script>

<Page title="Shares" lede="Links to the full pass mesh and its About card on the Recce server. Removing one stops the link working for everyone.">
  {#if error}<Banner ondismiss={() => (error = '')}>{error}</Banner>{/if}

  <Panel title="Make a share link">
    <form class="make" onsubmit={make}>
      <label class="field">Who can open it
        <select class="input" bind:value={kind}>
          <option value="anonymous">Anyone with the link</option>
          <option value="protected">Anyone with the link and the password</option>
        </select>
      </label>
      {#if kind === 'protected'}
        <label class="field grow">Password
          <input class="input mono" type="password" autocomplete="new-password" placeholder="8 characters or more" bind:value={password} aria-invalid={problem ? 'true' : undefined} />
          {#if problem}<span class="err">{problem}</span>{/if}
        </label>
      {/if}
      <label class="field">Works for
        <select class="input" bind:value={lifetime}>
          {#each LIFETIMES as l, i (l.label)}<option value={i}>{l.label}</option>{/each}
        </select>
      </label>
      <button class="btn primary" type="submit" disabled={!canMake}><Icon of={ShareNetwork} />Make a share link</button>
    </form>
  </Panel>

  {#if loaded && !shares.length && !error}
    <EmptyState icon={ShareNetwork} title="Nothing shared yet">
      <p>A share publishes the latest full pass. It needs a finished full pass and the Recce server it ran on.</p>
      {#snippet actions()}<a class="btn" href={`/projects/${info.id}/jobs`}>See the jobs</a>{/snippet}
    </EmptyState>
  {/if}

  {#if live.length}
    <div class="table" role="table" aria-label="Live shares">
      <div class="row head" role="row"><span role="columnheader">Link</span><span role="columnheader">For</span><span role="columnheader">Made</span><span role="columnheader">Expires</span><span role="columnheader">Views</span><span role="columnheader">Reconstruction</span><span></span></div>
      {#each live as s (s.share_id)}
        <div class="row" role="row">
          <span class="url" role="cell"><a class="mono" href={s.url} target="_blank" rel="noreferrer">{s.url}<Icon of={ArrowSquareOut} size={12} /></a></span>
          <span role="cell">{kindLabel(s.kind)}</span>
          <span role="cell" class="faint">{when(s.created_at)}</span>
          <span role="cell" class={[s.expired && 'err']}>{expiryText(s)}</span>
          <span role="cell" class="mono faint">{viewsText(s.views)}</span>
          <span role="cell" class="mono faint">{s.reconstruction ?? 'unknown'}</span>
          <span class="acts" role="cell">
            <button class="iconbtn" onclick={() => copy(s)} aria-label="Copy the link" title="Copy"><Icon of={copied === s.share_id ? Check : Copy} on={copied === s.share_id} /></button>
            <button class={['btn small', confirming === s.share_id && 'danger']} onclick={() => revoke(s)} onblur={() => confirming === s.share_id && (confirming = null)}>
              <Icon of={Trash} />{confirming === s.share_id ? 'Remove for everyone' : 'Remove'}
            </button>
          </span>
        </div>
      {/each}
    </div>
  {/if}

  {#if removed.length}
    <section>
      <h3 class="subhead">Removed</h3>
      <ul class="removed">
        {#each removed as s (s.share_id)}<li><s class="mono">{s.url}</s><span class="faint">removed {when(s.revoked_at!)}</span></li>{/each}
      </ul>
    </section>
  {/if}
</Page>

<style>
  .table { display: grid; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-raised); overflow: hidden; }
  .row { display: grid; grid-template-columns: minmax(0, 2.4fr) minmax(0, 1.2fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, .8fr) minmax(0, 1fr) 236px; gap: var(--sp-3); align-items: center; padding: var(--sp-3) var(--sp-4); border-top: 1px solid var(--border); }
  .row.head { border-top: 0; font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); background: var(--bg-panel); }
  .make { display: flex; flex-wrap: wrap; gap: var(--sp-3); align-items: end; }
  .grow { flex: 1; min-width: 12rem; }
  .url { min-width: 0; }
  .url a { display: inline-flex; gap: var(--sp-1); align-items: center; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .acts { display: flex; gap: var(--sp-2); justify-content: flex-end; }
  .btn.danger { border-color: var(--error-ink); color: var(--error-ink); }
  .subhead { font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); margin-bottom: var(--sp-2); }
  .removed { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-1); font-size: var(--fs-sm); color: var(--text-dim); }
  .removed li { display: flex; gap: var(--sp-3); justify-content: space-between; min-width: 0; }
  .removed s { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  @media (max-width: 760px) {
    .row { grid-template-columns: minmax(0, 1fr) auto; }
    .acts { min-width: 0; }
    .row.head { display: none; }
    .row > :nth-child(2), .row > :nth-child(3), .row > :nth-child(4), .row > :nth-child(5), .row > :nth-child(6) { display: none; }
  }
</style>
