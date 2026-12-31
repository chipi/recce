<script lang="ts">
  // The setup after a Studio's first start: a page of its own over the one the person was going
  // to, which follows when it closes. Every step can be skipped.
  import { onDestroy, onMount, untrack } from 'svelte';
  import { api, type SetupStepId } from '../api.ts';
  import { auth } from '../auth.svelte.ts';
  import { after, before, shownSteps, startAt, summaryLines, TITLES, stateWord, type At } from '../setup.ts';
  import { setup } from '../setup.svelte.ts';
  import { computer } from '../programs.svelte.ts';
  import { makesModelsHere } from '../programs.ts';
  import ThisComputer from '../ThisComputer.svelte';
  import Icon from '../Icon.svelte';
  import Archive from 'phosphor-svelte/lib/ArchiveIcon';
  import ArrowLeft from 'phosphor-svelte/lib/ArrowLeftIcon';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import CircleDashed from 'phosphor-svelte/lib/CircleDashedIcon';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';
  import FolderOpen from 'phosphor-svelte/lib/FolderOpenIcon';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';
  import MinusCircle from 'phosphor-svelte/lib/MinusCircleIcon';
  import Plugs from 'phosphor-svelte/lib/PlugsIcon';
  import PermissionsAsk from '../PermissionsAsk.svelte';
  import CatalogStep from './CatalogStep.svelte';
  import NodesStep from './NodesStep.svelte';
  import PhoneStep from './PhoneStep.svelte';
  import RenderingStep from './RenderingStep.svelte';

  const icons = { catalog: Archive, permissions: FolderOpen, rendering: Plugs, nodes: HardDrives, phone: DeviceMobile };
  const marks = { done: CheckCircle, skipped: MinusCircle, todo: CircleDashed, not_applicable: MinusCircle };

  const view = $derived(setup.view!);
  const here = $derived(makesModelsHere(computer.view));
  const cannot = $derived(computer.view?.state === 'failed' || computer.view?.state === 'other_node');
  let at = $state<At>(untrack(() => startAt(setup.view!, setup.again, makesModelsHere(computer.view))));
  let error = $state('');
  let heading = $state<HTMLElement>();

  const steps = $derived(shownSteps(view, here));
  const current = $derived(steps.find((s) => s.id === at));
  const back = $derived(before(view, at, here));

  // While "Close" or "Skip all" is on its way, nothing else of the flow answers.
  let leaving = $state(false);
  let gone = false;
  onDestroy(() => (gone = true));

  function close() {
    setup.open = false;
  }
  async function guarded(run: () => Promise<void>) {
    error = '';
    try {
      await run();
    } catch (e) {
      error = (e as Error).message;
    }
  }
  async function go(to: At) {
    at = to;
    // The summary is the end: from here the setup is not shown by itself again.
    if (to === 'summary') await guarded(async () => void (setup.view = await api.setupRecord('all', 'done')));
    queueMicrotask(() => heading?.focus());
  }
  async function record(step: SetupStepId, state: 'done' | 'skipped') {
    await guarded(async () => {
      setup.view = await api.setupRecord(step, state);
      await go(after(setup.view, step, here));
    });
  }
  async function skipAll() {
    leaving = true;
    await guarded(async () => {
      setup.view = await api.setupRecord('all', 'skipped');
      // Left and opened again from the palette meanwhile: that flow is not this one's to close.
      if (!gone) close();
    });
    leaving = false;
  }
  async function reload() {
    await guarded(async () => void (setup.view = await api.setup()));
  }
  onMount(() => {
    if (at === 'summary') void go('summary');
  });
</script>

{#if auth.token}
  <div class="setup" inert={leaving} aria-busy={leaving}>
    <header>
      <span class="brand"><i aria-hidden="true"></i>Set up Recce</span>
      {#if at !== 'summary'}<button type="button" class="btn" disabled={leaving} onclick={skipAll}>{setup.again ? 'Close' : 'Skip all'}</button>{/if}
    </header>
    <nav aria-label="Setup steps">
      <ol>
        {#each steps as s (s.id)}
          <li>
            <button type="button" class={[at === s.id && 'on']} aria-current={at === s.id ? 'step' : undefined} onclick={() => go(s.id)}>
              <Icon of={icons[s.id]} on={at === s.id} />
              <span class="name">{TITLES[s.id]}</span>
              <span class={['mark', s.state]} title={stateWord(s)}><Icon of={marks[s.state]} size={14} on={s.state === 'done'} /><span class="sr">{stateWord(s)}</span></span>
            </button>
          </li>
        {/each}
      </ol>
    </nav>
    <section aria-labelledby="setup-step">
      <h1 id="setup-step" tabindex="-1" bind:this={heading}>
        {at === 'summary' ? 'Ready' : { catalog: 'Where your projects live', permissions: 'Let the Studio read your photographs', rendering: 'Rendering', nodes: 'Render nodes', phone: 'Pair a phone' }[at]}
      </h1>
      {#if error}<p class="note err" role="alert">{error}</p>{/if}
      {#if cannot || (here && (at === 'catalog' || at === 'summary'))}<ThisComputer />{/if}
      {#if at === 'catalog'}
        <CatalogStep done={() => record('catalog', 'done')} />
      {:else if at === 'permissions'}
        <PermissionsAsk
          laterLabel={current?.state === 'done' ? 'Continue' : 'Not now'}
          later={() => record('permissions', current?.state === 'done' ? 'done' : 'skipped')}
          done={() => record('permissions', 'done')}
        />
      {:else if at === 'rendering'}
        <RenderingStep linked={current?.state === 'done' && view.role ? current.detail : ''} onlinked={reload} done={() => record('rendering', 'done')} without={() => record('rendering', 'skipped')} />
      {:else if at === 'nodes'}
        <NodesStep role={view.role} done={() => record('nodes', 'done')} later={() => record('nodes', 'skipped')} />
      {:else if at === 'phone'}
        <PhoneStep done={(paired) => record('phone', paired ? 'done' : 'skipped')} />
      {:else}
        <ul class="summary">
          {#each summaryLines(view, here) as l (l.id)}
            <li>
              <span class={['mark', l.state]}><Icon of={marks[l.state]} on={l.state === 'done'} /></span>
              <div>
                <p><b>{l.title}</b> · {l.word}</p>
                {#if l.detail}<p class="note detail">{l.detail}</p>{/if}
                <p class="note">Change it in {#if l.where.href}<a href={l.where.href} onclick={close}>{l.where.label}</a>{:else}{l.where.label}{/if}.</p>
              </div>
            </li>
          {/each}
        </ul>
        <div class="acts"><button type="button" class="btn primary" onclick={close}>Open the Studio</button></div>
      {/if}
      <footer>
        {#if back}<button type="button" class="btn" onclick={() => go(back)}><Icon of={ArrowLeft} />Back</button>{/if}
        {#if current}<button type="button" class="btn skip" onclick={() => record(current.id, 'skipped')}>Skip this step</button>{/if}
      </footer>
    </section>
  </div>
{/if}

<style>
  .setup {
    display: grid; grid-template-columns: 14rem minmax(0, 40rem); grid-template-areas: 'head head' 'rail step';
    justify-content: center; align-content: start; gap: var(--sp-6); padding: var(--sp-6) var(--sp-4); min-width: 0;
  }
  .setup :global(.btn), .setup :global(.input) { height: 36px; }
  .setup :global(.btn.small) { height: 28px; }
  .setup :global(.input) { width: 100%; min-width: 0; }
  /* An option such as --host is never broken at its hyphens. */
  .setup :global(.note .mono:not(.wrap)) { white-space: nowrap; }
  .setup :global(textarea.input) { height: auto; }
  header { grid-area: head; display: flex; justify-content: space-between; align-items: center; gap: var(--sp-3); }
  .brand { display: flex; align-items: center; gap: var(--sp-2); font-size: var(--fs-xl); font-weight: 600; }
  .brand i { width: 14px; height: 14px; border-radius: var(--r-1); background: conic-gradient(from 210deg, var(--accent), var(--new), var(--truth), var(--accent)); }
  nav { grid-area: rail; }
  ol, ul { list-style: none; margin: 0; padding: 0; }
  ol { display: grid; gap: var(--sp-1); }
  nav button { display: flex; align-items: center; gap: var(--sp-2); width: 100%; min-height: 36px; padding: 0 var(--sp-3); border: 1px solid transparent; border-radius: var(--r-2); background: transparent; color: var(--text-dim); cursor: pointer; text-align: left; }
  nav button:hover { background: var(--bg-hover); }
  nav button.on { background: var(--bg-raised); border-color: var(--border); color: var(--text); font-weight: 500; }
  .name { flex: 1; white-space: nowrap; }
  .mark { display: inline-flex; color: var(--text-faint); }
  .mark.done { color: var(--truth-ink); }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  section { grid-area: step; display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--sp-4); align-content: start; min-width: 0; padding: var(--sp-5); background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3); }
  h1 { font-size: var(--fs-2xl); outline: none; }
  section :global(.acts) { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--sp-2); }
  footer { display: flex; gap: var(--sp-2); border-top: 1px solid var(--border); padding-top: var(--sp-3); }
  footer:empty { display: none; }
  .skip { margin-left: auto; }
  .summary { display: grid; gap: var(--sp-3); }
  .summary li { display: flex; gap: var(--sp-3); align-items: flex-start; }
  .summary div { min-width: 0; }
  .detail { overflow-wrap: anywhere; }
  @media (max-width: 700px) {
    .setup { grid-template-columns: minmax(0, 1fr); grid-template-areas: 'head' 'rail' 'step'; gap: var(--sp-3); padding: var(--sp-3); }
    ol { display: flex; flex-wrap: wrap; }
    nav button { width: auto; padding: 0 var(--sp-2); border-color: var(--border); }
    section { padding: var(--sp-4); }
  }
</style>
