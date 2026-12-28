<script lang="ts">
  // Workflows: the named bundles of settings from input to delivery, drawn as a flow of six phases.
  // Those shipped with Recce are read only; a person's are edited as a draft and saved as a new version.
  import { onMount, untrack } from 'svelte';
  import { catalogs } from '#lib/catalogs.svelte.ts';
  import { beforeNavigate } from '$app/navigation';
  import { api, type CatalogueStep, type NodesView, type SettingSpec, type Workflow, type WorkflowList, type WorkflowSteps } from '#lib/api.ts';
  import { auth } from '#lib/auth.svelte.ts';
  import { changed, choiceOptions, choiceWords, shownSettings, SETTING_WHY, numberField, defaultWorkflowId, draftOf, nodeStep, offers, olderRuns, skipNote, stateWords, stepsOn, targetsOf, toggleNode, usedWords, waitReason } from '#lib/workflows.ts';
  import { chosenServer, nodesOf } from '#lib/servers.ts';
  import Banner from '#lib/ui/Banner.svelte';
  import Segmented from '#lib/ui/Segmented.svelte';
  import HardDrives from 'phosphor-svelte/lib/HardDrivesIcon';
  import Icon from '#lib/Icon.svelte';
  import ProductIcon from '#lib/ProductIcon.svelte';
  import ArrowRight from 'phosphor-svelte/lib/ArrowRightIcon';
  import Lock from 'phosphor-svelte/lib/LockSimpleIcon';

  let list = $state<WorkflowList | null>(null);
  let shown = $state<Workflow | null>(null);
  let draft = $state<WorkflowSteps>({});
  let selected = $state('');
  let error = $state('');
  let busy = $state(false);
  let dialog = $state<{ kind: 'new' | 'duplicate' | 'rename' | 'delete'; name: string; description: string } | null>(null);
  let importInput = $state<HTMLInputElement>();
  // Null until the Studio has answered: then nothing is said about any server or node.
  let view = $state<NodesView | null>(null);
  let runsOn = $state<string | null>(null);
  let nodesError = $state('');
  let asked = 0;

  const catalogue = $derived(list?.catalogue ?? null);
  const summary = $derived(list?.workflows.find((w) => w.id === shown?.id) ?? null);
  const latest = $derived(shown ? Math.max(shown.version, ...shown.versions) : 0);
  const moved = $derived(!!shown && runsOn !== (shown.server ?? null));
  const dirty = $derived(!!catalogue && !!shown && !shown.system && (moved || changed(catalogue, shown.steps, draft)));
  const servers = $derived(view?.servers ?? []);
  const target = $derived(chosenServer(servers, runsOn));
  const nodes = $derived(nodesOf(view, runsOn));
  // '' stands for the Studio's default, which follows the choice made in Settings.
  const serverOptions = $derived([{ id: '', label: 'Default' }, ...servers.map((s) => ({ id: s.id, label: s.label }))]);
  const older = $derived(summary && !shown?.system ? olderRuns(summary.used_by, latest) : []);
  const step = $derived(catalogue?.steps.find((s) => s.id === selected) ?? catalogue?.steps[0] ?? null);
  const groups = [
    { label: 'Shipped with Recce', system: true },
    { label: 'Yours', system: false }
  ];

  const phaseName = (id: string) => catalogue?.phases.find((p) => p.id === id)?.name ?? id;
  const tint = (id: string) => `var(--phase-${phaseName(id).toLowerCase()})`;

  async function guarded(run: () => Promise<unknown>, label: string) {
    busy = true;
    error = '';
    try {
      await run();
    } catch (e) {
      error = `${label}: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }
  async function loadList() {
    list = await api.workflows();
  }
  async function open(id: string, version?: number) {
    const mine = ++asked;
    const w = await api.workflow(id, version);
    if (mine !== asked || !list) return;
    shown = w;
    draft = draftOf(list.catalogue, w.steps);
    runsOn = w.server ?? null;
  }
  async function load() {
    await guarded(async () => {
      await loadList();
      const id = shown?.id ?? defaultWorkflowId(list!.workflows) ?? list!.workflows[0]?.id;
      if (id) await open(id);
    }, 'The workflows did not load');
  }
  $effect(() => {
    void auth.token;
    // Which projects use a workflow is the open catalog's to say.
    void catalogs.generation;
    // A draft being edited is not replaced by the reload.
    untrack(() => void (dirty ? guarded(loadList, 'The workflows did not load') : load()));
  });

  let asking = false;
  async function refreshNodes() {
    if (asking) return;
    asking = true;
    try {
      view = await api.nodes();
      nodesError = '';
    } catch (e) {
      view = null;
      nodesError = `The render nodes did not load: ${(e as Error).message}`;
    } finally {
      asking = false;
    }
  }
  onMount(() => {
    void refreshNodes();
    const t = setInterval(refreshNodes, 3000);
    return () => clearInterval(t);
  });

  const discardOk = () => !dirty || confirm('Discard the unsaved changes to this workflow?');
  beforeNavigate((nav) => {
    if (dirty && (nav.type === 'leave' || !discardOk())) nav.cancel();
  });

  function pick(id: string, version?: number) {
    if (discardOk()) void guarded(() => open(id, version), 'The workflow did not load');
  }
  function ask(kind: NonNullable<typeof dialog>['kind']) {
    if ((kind === 'new' || kind === 'duplicate') && !discardOk()) return;
    const name = kind === 'duplicate' ? `${shown?.name} copy` : kind === 'new' ? '' : (shown?.name ?? '');
    dialog = { kind, name, description: shown?.description ?? '' };
  }
  async function submitDialog(e: Event) {
    e.preventDefault();
    const d = dialog;
    if (!d || !list) return;
    dialog = null;
    const name = d.name.trim();
    if (d.kind === 'new' || d.kind === 'duplicate') {
      const from = d.kind === 'duplicate' && shown ? { id: shown.id, version: shown.version } : undefined;
      await guarded(async () => {
        const w = await api.createWorkflow(name, from);
        await loadList();
        await open(w.id);
      }, d.kind === 'new' ? 'The workflow was not created' : 'The workflow was not duplicated');
    } else if (d.kind === 'rename' && shown) {
      const id = shown.id;
      const viewing = shown.version;
      const kept = dirty ? $state.snapshot(draft) : null;
      const keptOn = runsOn;
      await guarded(async () => {
        // A rename is a new version too: it carries the latest steps, not an older version on screen.
        const last = await api.workflow(id);
        await api.saveWorkflow(id, { name, description: d.description.trim(), steps: last.steps });
        await loadList();
        await open(id, kept ? viewing : undefined);
        if (kept) (draft = kept), (runsOn = keptOn);
      }, 'The workflow was not renamed');
    } else if (d.kind === 'delete' && shown) {
      const id = shown.id;
      await guarded(async () => {
        await api.deleteWorkflow(id);
        shown = null;
        await loadList();
        const next = defaultWorkflowId(list!.workflows);
        if (next) await open(next);
      }, 'The workflow was not deleted');
    }
  }
  async function save() {
    if (!shown) return;
    const id = shown.id;
    await guarded(async () => {
      // Sent only when changed: a server that was unlinked since does not stand in the way.
      await api.saveWorkflow(id, { steps: $state.snapshot(draft), ...(moved ? { server: runsOn } : {}) });
      await loadList();
      await open(id);
    }, 'The workflow was not saved');
  }
  function discard() {
    if (catalogue && shown) (draft = draftOf(catalogue, shown.steps)), (runsOn = shown.server ?? null);
  }
  async function importFile(e: Event) {
    const input = e.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file || !discardOk()) return;
    await guarded(async () => {
      const w = await api.importWorkflow(file);
      await loadList();
      await open(w.id);
    }, 'The workflow was not imported');
  }

  function setSetting(s: CatalogueStep, f: SettingSpec, raw: string) {
    const value = f.type === 'number' ? (raw === '' || Number.isNaN(Number(raw)) ? f.default : Number(raw)) : raw === '' && f.default === null ? null : raw;
    draft[s.id].settings[f.key] = value;
  }
  const escape = (e: KeyboardEvent) => e.key === 'Escape' && (dialog = null);
</script>

<svelte:window onkeydown={escape} />

<div class="wf">
  <aside aria-label="Workflows">
    {#each groups as g (g.label)}
      <section>
        <h2>{g.label}</h2>
        <ul>
          {#each (list?.workflows ?? []).filter((w) => w.system === g.system) as w (w.id)}
            <li>
              <button class={['btn', 'item', shown?.id === w.id && 'on']} aria-current={shown?.id === w.id ? 'true' : undefined} onclick={() => pick(w.id)}>
                <span>{w.name}</span>
                {#if w.system}<span class="locked"><Icon of={Lock} size={12} />locked</span>{/if}
              </button>
            </li>
          {:else}
            {#if list}<li class="note">{g.system ? 'None.' : 'None yet: duplicate one, or start a new one.'}</li>{/if}
          {/each}
        </ul>
      </section>
    {/each}
    <div class="acts">
      <button class="btn" onclick={() => ask('new')} disabled={!list || busy}>New</button>
      <button class="btn" onclick={() => importInput?.click()} disabled={!list || busy}>Import…</button>
      <input type="file" accept=".json,application/json" hidden bind:this={importInput} onchange={importFile} />
    </div>
  </aside>

  <div class="content">
    {#if error}
      <Banner ondismiss={() => (error = '')}>
        {error}
        {#snippet action()}{#if !list}<button class="btn small" onclick={load}>Try again</button>{/if}{/snippet}
      </Banner>
    {/if}

    {#if catalogue && shown && step}
      <header>
        <div class="titles">
          <h1>{shown.name}</h1>
          <p class="note">
            {shown.system ? 'System workflow' : 'Your workflow'} · version {shown.version} · {stepsOn(catalogue, draft)} of {catalogue.steps.length} steps on{summary ? ` · ${usedWords(summary.used_by, summary.used_elsewhere)}` : ''}
          </p>
          {#if shown.description}<p class="note">{shown.description}</p>{/if}
        </div>
        <div class="acts">
          {#if shown.versions.length > 1}
            <select
              class="input"
              aria-label="Version"
              value={shown.version}
              onchange={(e) => {
                const v = Number(e.currentTarget.value);
                e.currentTarget.value = String(shown!.version);
                pick(shown!.id, v);
              }}
            >
              {#each [...shown.versions].sort((a, b) => b - a) as v (v)}<option value={v}>Version {v}{v === latest ? ' (latest)' : ''}</option>{/each}
            </select>
          {/if}
          <button class="btn" onclick={() => ask('duplicate')} disabled={busy}>Duplicate</button>
          <button class="btn" onclick={() => guarded(() => api.exportWorkflow(shown!.id, shown!.name), 'The export failed')} disabled={busy}>Export</button>
          {#if !shown.system}
            <button class="btn" onclick={() => ask('rename')} disabled={busy}>Rename</button>
            <button class="btn danger" onclick={() => ask('delete')} disabled={busy}>Delete</button>
          {/if}
        </div>
      </header>

      {#if shown.system}
        <p class="box note">A workflow shipped with Recce stays as it is: it cannot be changed or deleted. <b>Duplicate it to make your own.</b></p>
      {/if}
      {#each older as r (r.version)}
        <div class="box note">
          {r.projects.length === 1 ? '1 project runs' : `${r.projects.length} projects run`} version {r.version} and {r.projects.length === 1 ? 'stays' : 'stay'} on it until run again with the new version.
          <details>
            <summary>See {r.projects.length === 1 ? 'the project' : `the ${r.projects.length} projects`}</summary>
            <ul>{#each r.projects as p (p.id)}<li><a href={`/projects/${p.id}`}>{p.name}</a></li>{/each}</ul>
          </details>
        </div>
      {/each}
      {#if view && !servers.length}
        <p class="box note">No Recce server is linked, so no render node is shown. <a href="/settings#server">Link one in Settings.</a></p>
      {:else if target.server}
        <div class="renders">
          <span class="on"><Icon of={HardDrives} />Renders on</span>
          {#if servers.length > 1 || target.gone}
            {#if servers.length <= 3 && !shown.system}
              <div class="pickserver">
                <Segmented label="Renders on" options={serverOptions} value={target.gone ? '' : (runsOn ?? '')} onchange={(id) => (runsOn = id || null)} />
              </div>
            {:else}
              <select class="input" aria-label="Renders on" disabled={shown.system} value={target.gone ? '' : (runsOn ?? '')} onchange={(e) => (runsOn = e.currentTarget.value || null)}>
                {#each serverOptions as o (o.id)}<option value={o.id}>{o.label}</option>{/each}
              </select>
            {/if}
          {/if}
          <!-- A chosen segment or menu entry already names the server. -->
          {#if !runsOn || target.gone || servers.length < 2}<span class="note">{target.server.label}</span>{/if}
          {#if !target.server.reachable}<span class="err">not answering</span>{/if}
        </div>
        {#if target.gone}<Banner tone="warn">The server this workflow names is no longer linked: it runs on {target.server.label}.</Banner>{/if}
      {/if}
      {#if nodesError}<Banner tone="warn">{nodesError}</Banner>{/if}

      {#if dirty}
        <div class="box save" role="status">
          <span>Unsaved changes.</span>
          <button class="btn" onclick={discard} disabled={busy}>Discard changes</button>
          <button class="btn primary" onclick={save} disabled={busy}>Save as version {latest + 1}</button>
        </div>
      {/if}

      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="flowbox" role="region" aria-label="The flow" tabindex="0">
        <ol class="flow">
          {#each catalogue.phases as phase, i (phase.id)}
            {#if i}<li class="arrow" aria-hidden="true"><Icon of={ArrowRight} size={18} /></li>{/if}
            <li class="phase" style:--pc={tint(phase.id)}>
              <h3><span class="dot"></span>{i + 1} · {phase.name}</h3>
              {#each catalogue.steps.filter((s) => s.phase === phase.id) as s (s.id)}
                {const state = $derived(draft[s.id])}
                <div class={['card', step.id === s.id && 'sel', !state.on && 'off']}>
                  <button class="pick" aria-current={step.id === s.id ? 'true' : undefined} onclick={() => (selected = s.id)}>
                    <b>{#if s.stage}<ProductIcon name={s.stage} on={step.id === s.id} />{/if}<span>{s.name}</span></b>
                    <span class="sub">{s.sub}</span>
                    {#if !s.built}<span class="sub">not built yet</span>{/if}
                    {#if nodeStep(s)}
                      <span class="targets">
                        {#if !state.nodes}
                          <span>any node</span>
                          {#each targetsOf(s.stage, null, nodes ?? []) as t (t.name)}
                            <span class={['dot', t.state]} title="{t.name}: {stateWords[t.state!]}"></span><span class="sr">{t.name} {stateWords[t.state!]}</span>
                          {/each}
                        {:else}
                          {#each state.nodes as name (name)}
                            {const n = $derived(nodes?.find((x) => x.name === name))}
                            <span class="target" title={n ? stateWords[n.state] : undefined}>
                              {#if nodes}<span class={['dot', n?.state]}></span>{/if}{name}{#if n}<span class="sr">{stateWords[n.state]}</span>{/if}
                            </span>
                          {/each}
                        {/if}
                        {#if nodes && skipNote(s.id, s.stage, draft, nodes)}<span class="faint">skipped</span>
                        {:else if state.on && nodes && waitReason(s.stage, state.nodes, nodes)}<span class="waits">would wait</span>{/if}
                      </span>
                    {/if}
                  </button>
                  {#if s.kind === 'always'}
                    <span class="side always">always</span>
                  {:else}
                    <button
                      class="side switch"
                      aria-pressed={state.on}
                      aria-label={s.name}
                      disabled={shown.system || (!s.built && !state.on)}
                      onclick={() => (state.on = !state.on)}
                    >{state.on ? 'ON' : 'OFF'}</button>
                  {/if}
                </div>
              {/each}
            </li>
          {/each}
        </ol>
      </div>

      {const state = $derived(draft[step.id])}
      <section class="detail" style:--pc={tint(step.phase)} aria-label="The chosen step">
        <div class="about">
          <p class="kind">{phaseName(step.phase)} · {step.kind === 'always' ? 'Always runs' : 'Optional step'}{step.built ? '' : ' · Not built yet'}</p>
          <h2 class="named">{#if step.stage}<ProductIcon name={step.stage} size={18} on />{/if}<span>{step.name}</span></h2>
          <p class="note">{step.sub}</p>
        </div>
        <div class="fields">
          {#each shownSettings(step.settings, state.settings) as f (step.id + f.key)}
            {const value = $derived(state.settings[f.key] ?? '')}
            {const num = $derived(f.type === 'number' ? numberField(f) : null)}
            <label class="field">{num?.label ?? f.label}
              {#if f.type === 'choice'}
                <select class="input" value={String(value)} disabled={shown.system} onchange={(e) => setSetting(step, f, e.currentTarget.value)}>
                  {#each choiceOptions(f, String(value)).filter((c) => c || (f.key !== 'port' && f.key !== 'lens')) as c (c)}<option value={c}>{choiceWords(f.key, c) || 'None'}</option>{/each}
                </select>
              {:else}
                <input class="input" type={f.type === 'number' ? 'number' : 'text'} step={num ? (Number.isInteger(num.min) ? 1 : 'any') : undefined} min={num?.min} max={num?.max} {value} disabled={shown.system} onchange={(e) => setSetting(step, f, e.currentTarget.value)} />
                {#if num?.hint}<small class="faint">{num.hint}</small>{/if}
              {/if}
              {#if SETTING_WHY[f.key]}<small class="faint">{SETTING_WHY[f.key]}</small>{/if}
            </label>
          {/each}
          {#if nodeStep(step)}
            {const offering = $derived((nodes ?? []).filter((n) => offers(n, step.stage)))}
            {const others = $derived((state.nodes ?? []).filter((name) => !offering.some((n) => n.name === name)))}
            {const waits = $derived(state.on && nodes ? waitReason(step.stage, state.nodes, nodes) : null)}
            <fieldset disabled={shown.system}>
              <legend>Runs on</legend>
              <label class="check"><input type="checkbox" checked={!state.nodes} disabled={!state.nodes} onchange={() => (state.nodes = null)} />Any node that can</label>
              {#each offering as n (n.id)}
                <label class="check">
                  <input type="checkbox" checked={state.nodes?.includes(n.name) ?? false} onchange={() => (state.nodes = toggleNode(state.nodes, n.name))} />
                  <span class={['dot', n.state]}></span>{n.name}<span class="faint">{stateWords[n.state]}</span>
                </label>
              {/each}
              {#each others as name (name)}
                <label class="check">
                  <input type="checkbox" checked onchange={() => (state.nodes = toggleNode(state.nodes, name))} />
                  {name}<span class="faint">{!nodes ? '' : !nodes.some((n) => n.name === name) ? 'not on this server' : nodes.some((n) => n.name === name && n.stages.includes(step.stage)) ? 'older than the server for this stage' : 'does not offer this stage'}</span>
                </label>
              {/each}
              {const skipped = $derived(nodes ? skipNote(step.id, step.stage, draft, nodes) : null)}
              {#if skipped}<p class="note">{skipped}</p>{:else if waits}<p class="note waits">{waits}</p>{/if}
            </fieldset>
          {/if}
          {#if !step.settings.length && !nodeStep(step)}<p class="note">This step has no settings.</p>{/if}
        </div>
      </section>
    {:else if !error}
      <p class="note">Loading…</p>
    {/if}
  </div>
</div>

{#if dialog}
  <div class="scrim" role="presentation" onclick={() => (dialog = null)}></div>
  <form class="dialog" onsubmit={submitDialog}>
    {#if dialog.kind === 'delete'}
      <p>Delete <b>{shown?.name}</b>? Every version of it goes. A workflow that projects use is kept.</p>
    {:else}
      <!-- svelte-ignore a11y_autofocus -->
      <label class="field">Name<input class="input" required autofocus bind:value={dialog.name} /></label>
      {#if dialog.kind === 'rename'}
        <label class="field">Description<input class="input" bind:value={dialog.description} /></label>
        <p class="note">Saving makes a new version.</p>
      {/if}
    {/if}
    <div class="acts">
      <button class="btn" type="button" onclick={() => (dialog = null)}>Cancel</button>
      <button class={['btn', dialog.kind === 'delete' ? 'danger' : 'primary']} type="submit" disabled={dialog.kind !== 'delete' && !dialog.name.trim()}>
        {dialog.kind === 'new' ? 'Create' : dialog.kind === 'duplicate' ? 'Duplicate' : dialog.kind === 'rename' ? 'Save' : 'Delete'}
      </button>
    </div>
  </form>
{/if}

<style>
  .wf { display: grid; grid-template-columns: 250px minmax(0, 1fr); min-height: 100%; }
  .wf .btn, .wf .input, .dialog .btn, .dialog .input { height: 36px; }
  aside { display: flex; flex-direction: column; gap: var(--sp-4); padding: var(--sp-4); background: var(--bg-panel); border-right: 1px solid var(--border); min-width: 0; }
  aside h2 { margin-bottom: var(--sp-2); font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-dim); }
  aside ul { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); }
  .item { width: 100%; height: auto !important; min-height: 44px; justify-content: space-between; text-align: left; white-space: normal; }
  .item.on { border-color: var(--accent); background: var(--accent-soft); }
  .locked { display: inline-flex; align-items: center; gap: var(--sp-1); font-size: var(--fs-xs); color: var(--text-dim); }
  .acts { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  .content { display: flex; flex-direction: column; gap: var(--sp-3); padding: var(--sp-4) var(--sp-5); min-width: 0; }
  header { display: flex; flex-wrap: wrap; gap: var(--sp-3); align-items: center; justify-content: space-between; }
  .titles { display: grid; gap: var(--sp-1); min-width: 0; }
  h1 { font-size: var(--fs-2xl); overflow-wrap: anywhere; }
  .danger { color: var(--error-ink); }
  .box { padding: var(--sp-3); border: 1px solid var(--border-strong); border-radius: var(--r-3); background: var(--bg-raised); }
  .box ul { margin: var(--sp-2) 0 0; padding-left: var(--sp-5); }
  summary { cursor: pointer; color: var(--accent-ink); width: fit-content; }
  .save { display: flex; flex-wrap: wrap; gap: var(--sp-2); align-items: center; border-color: var(--accent); }
  .save span { margin-right: auto; }
  .renders { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-2) var(--sp-3); min-width: 0; }
  .renders .on { display: inline-flex; align-items: center; gap: var(--sp-2); font-weight: 600; }
  .pickserver { min-width: 0; max-width: 100%; }
  .renders .input { max-width: 100%; }
  .renders .note { overflow-wrap: anywhere; }
  .flowbox { position: relative; flex: none; overflow-x: auto; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-panel); padding: var(--sp-3); }
  .flow { list-style: none; margin: 0; padding: 0; display: flex; gap: var(--sp-1); align-items: flex-start; min-width: 1040px; }
  .phase { flex: 1 1 150px; min-width: 150px; display: flex; flex-direction: column; gap: var(--sp-2); }
  .arrow { flex: none; display: flex; padding-top: var(--sp-2); color: var(--text-dim); }
  h3 {
    display: flex; align-items: center; gap: var(--sp-2); height: 32px; margin: 0; padding: 0 var(--sp-3); border-radius: var(--r-3);
    border: 1px solid var(--pc); background: color-mix(in srgb, var(--pc) 12%, transparent); color: var(--pc);
    font-size: var(--fs-sm); letter-spacing: .06em; text-transform: uppercase; white-space: nowrap;
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--text-faint); flex: none; display: inline-block; }
  h3 .dot { background: var(--pc); }
  .dot.idle { background: var(--truth); }
  .dot.busy { background: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .dot.paused { background: var(--warn); }
  .dot.offline { background: var(--error); }
  .card { display: flex; align-items: stretch; min-height: 64px; border: 1px solid var(--border-strong); border-radius: var(--r-3); background: var(--bg-raised); }
  .card.off { border-style: dashed; }
  .card.off b { color: var(--text-dim); font-weight: 500; }
  .card.off .sub, .card.off .targets { color: var(--text-faint); }
  .card.sel { border-color: var(--pc); background: color-mix(in srgb, var(--pc) 12%, var(--bg-raised)); }
  .pick { flex: 1; min-width: 0; display: grid; align-content: center; gap: 2px; text-align: left; padding: var(--sp-2) var(--sp-3); border: 0; background: transparent; cursor: pointer; overflow-wrap: anywhere; }
  .pick b { font-weight: 600; display: flex; align-items: center; gap: var(--sp-1); min-width: 0; }
  .pick b span, .named span { min-width: 0; }
  .named { display: flex; align-items: center; gap: var(--sp-2); }
  .sub { font-size: var(--fs-xs); color: var(--text-dim); }
  .targets { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-1); font-size: var(--fs-xs); color: var(--text-dim); }
  .target { display: inline-flex; align-items: center; gap: var(--sp-1); }
  .waits { color: var(--warn-ink); }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  .side { width: 44px; flex: none; display: flex; align-items: center; justify-content: center; border: 0; border-left: 1px solid var(--border-strong); background: transparent; font-size: var(--fs-xs); }
  .always { color: var(--text-dim); font-size: 10px; }
  .switch { cursor: pointer; font-weight: 600; color: var(--text-dim); border-radius: 0 var(--r-3) var(--r-3) 0; }
  .switch[aria-pressed='true'] { color: var(--pc); }
  .switch:disabled { cursor: default; }
  .detail { display: flex; flex-wrap: wrap; gap: var(--sp-5); padding: var(--sp-4); border: 1px solid var(--pc); border-radius: var(--r-3); background: var(--bg-panel); }
  .about { flex: 1 1 260px; min-width: 0; display: grid; gap: var(--sp-2); align-content: start; }
  .kind { font-size: var(--fs-xs); font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--pc); }
  .about h2 { font-size: var(--fs-xl); }
  .fields { flex: 2 1 360px; min-width: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 220px), 1fr)); gap: var(--sp-3); align-content: start; }
  fieldset { grid-column: 1 / -1; border: 0; margin: 0; padding: 0; min-width: 0; display: grid; }
  legend { padding: 0; font-size: var(--fs-sm); color: var(--text-dim); }
  .check { display: flex; align-items: center; gap: var(--sp-2); min-height: 36px; }
  .scrim { position: fixed; inset: 0; background: var(--scrim); z-index: 40; }
  .dialog { position: fixed; z-index: 41; left: 50%; top: 30%; transform: translateX(-50%); width: min(440px, calc(100vw - 32px)); background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--r-3); padding: var(--sp-4); display: grid; gap: var(--sp-3); box-shadow: var(--shadow-pop); }
  .dialog .acts { justify-content: flex-end; }
  @media (max-width: 760px) {
    .wf { grid-template-columns: minmax(0, 1fr); align-content: start; }
    aside { border-right: 0; border-bottom: 1px solid var(--border); }
    .content { padding: var(--sp-4) var(--sp-3); }
  }
</style>
