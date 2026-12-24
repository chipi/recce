<script lang="ts">
  // Develop: per light group, the neutral rendition geometry reads and an optional look for the
  // texture, compared with the photograph as imported.
  import { onMount, tick } from 'svelte';
  import { beforeNavigate } from '$app/navigation';
  import { api, type DevelopPreset, type DevelopSample, type DevelopView, type LightGroup, type Recipe } from '#lib/api.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame } from '#lib/frame.svelte.ts';
  import { thumbCache } from '#lib/thumbs.ts';
  import {
    CHANNELS, RANGE_NAMES, TONE_SLIDERS, applyPreset, asPreset, changes, formatSize, gradeIndex, groupLevel, matchingPreset,
    presetsFor, rangeChanged, sameRecipe, withGrade, type Draft, type Rendition
  } from '#lib/develop.ts';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import EmptyState from '#lib/ui/EmptyState.svelte';
  import Slider from '#lib/ui/Slider.svelte';
  import Segmented from '#lib/ui/Segmented.svelte';
  import type { Component } from 'svelte';
  import Thermometer from 'phosphor-svelte/lib/ThermometerIcon';
  import Drop from 'phosphor-svelte/lib/DropIcon';
  import Sun from 'phosphor-svelte/lib/SunIcon';
  import SunDim from 'phosphor-svelte/lib/SunDimIcon';
  import Moon from 'phosphor-svelte/lib/MoonIcon';
  import CircleHalf from 'phosphor-svelte/lib/CircleHalfIcon';
  import Palette from 'phosphor-svelte/lib/PaletteIcon';
  import Waves from 'phosphor-svelte/lib/WavesIcon';
  import CloudFog from 'phosphor-svelte/lib/CloudFogIcon';
  import Compare from '#lib/ui/Compare.svelte';
  import Icon from '#lib/Icon.svelte';
  import Images from 'phosphor-svelte/lib/ImagesIcon';

  const info = projectInfo();
  const PREVIEW_SIDE = 1600;
  const THUMB_SIDE = 240;

  let view = $state<DevelopView | null>(null);
  let presets = $state<DevelopPreset[]>([]);
  // Short names for the bar; the full name is the segment's title and the line under it.
  // An icon and a colour per control, so the panel reads at a glance (RC-IA, Controls).
  const ICONS: Record<string, Component> = { temperature: Thermometer, tint: Drop, exposure: Sun, contrast: CircleHalf, saturation: Palette, red: Waves, dehaze: CloudFog };
  const TINTS: Record<string, string> = { temperature: 'var(--new)', tint: 'var(--phase-colour)', exposure: 'var(--warn)', contrast: 'var(--text-dim)', saturation: 'var(--accent)', red: 'var(--ch-red)', dehaze: 'var(--truth)' };
  const RANGE_ICONS: Component[] = [Moon, CircleHalf, SunDim];
  const SHORT: Record<string, string> = { 'underwater-blue': 'UW blue', 'underwater-green': 'UW green', 'underwater-lights': 'UW lights' };
  let groupId = $state('');
  let picked = $state<Record<string, string>>({});
  // Unsaved settings per group, so changing group loses nothing.
  let drafts = $state<Record<string, Draft>>({});
  let rend = $state<Rendition>('matching');
  let range = $state(0);
  let error = $state('');
  let previewError = $state('');
  let saved = $state('');
  let saving = $state(false);
  let busy = $state(false);
  let shown = $state.raw<{ key: string; before: string; after: string } | null>(null);
  let thumbUrls = $state<Record<string, string>>({});

  const group = $derived(view?.groups.find((g) => g.id === groupId) ?? null);
  const photo = $derived(group ? (picked[group.id] ?? group.samples[0]?.photo_id ?? '') : '');
  const asSaved = (g: LightGroup): Draft => ({ matching: g.matching, look: g.look });
  const draft = $derived(group ? (drafts[group.id] ?? asSaved(group)) : null);
  const editing = $derived<Rendition>(rend === 'look' && draft?.look ? 'look' : 'matching');
  const recipe = $derived(draft ? (editing === 'look' ? draft.look! : draft.matching) : null);
  const level = $derived(group ? groupLevel(presets, group.preset, group.matching) : 0);
  const chips = $derived(presetsFor(presets, editing));
  const active = $derived(recipe ? matchingPreset(recipe, chips, level, editing === 'matching' ? group?.preset : '') : null);
  const dirty = $derived(!!group && !!drafts[group.id]);

  const title = $derived(rend === 'matching' ? 'Matching rendition' : draft?.look ? 'Look rendition' : 'Look: same as matching');
  const subtitle = $derived(rend === 'matching' ? 'what COLMAP and the dense stages read' : 'what the texture and the splat are painted from');
  const help = $derived(
    rend === 'matching'
      ? 'Kept neutral and the same for every photograph of the group. No sharpening, no grading: they move features and cause seams.'
      : draft?.look
        ? 'Changes colour on the model only. Change it later and Recce paints the texture again; the geometry stays.'
        : 'Off: the texture is painted from the matching rendition. Nothing extra is stored or computed.'
  );

  $effect(() => {
    frame.crumbs = [{ label: 'Projects', href: '/' }, { label: info.name || info.id, href: `/projects/${info.id}` }, { label: 'Develop' }];
  });

  const life = new AbortController();
  const thumbs = thumbCache(info.id);
  const originals = new Map<string, Promise<string>>();
  const ownThumbs: string[] = [];
  const asked = new Set<string>();
  let request: AbortController | null = null;

  async function load() {
    const [d, p] = await Promise.allSettled([api.develop(info.id, life.signal), api.developPresets(life.signal)]);
    if (life.signal.aborted) return;
    if (p.status === 'fulfilled') presets = p.value.presets;
    else error = `The presets did not load: ${(p.reason as Error).message}`;
    if (d.status === 'fulfilled') {
      view = d.value;
      groupId = d.value.groups[0]?.id ?? '';
    } else error = `The light groups did not load: ${(d.reason as Error).message}`;
  }

  onMount(() => {
    void load();
    return () => {
      life.abort();
      request?.abort();
      thumbs.dispose();
      for (const u of originals.values()) void u.then(URL.revokeObjectURL, () => {});
      for (const u of ownThumbs) URL.revokeObjectURL(u);
      if (shown) URL.revokeObjectURL(shown.after);
      clearFrame();
    };
  });

  beforeNavigate((nav) => {
    if (Object.keys(drafts).length && (nav.type === 'leave' || !confirm('Discard the unsaved develop settings?'))) nav.cancel();
  });

  async function loadThumb(gid: string, s: DevelopSample) {
    // A light group is a run, so its id is the thumbnail's run; a preview stands in if it is not.
    let url = await thumbs.get(gid, s.photo_id);
    if (!url) {
      try {
        url = URL.createObjectURL(await api.developPreview(info.id, gid, { photo_id: s.photo_id, recipe: null, long_side: THUMB_SIDE }, life.signal));
        ownThumbs.push(url);
      } catch {
        return;
      }
    }
    thumbUrls[`${gid}/${s.photo_id}`] = url;
  }
  $effect(() => {
    for (const s of group?.samples ?? []) {
      const key = `${group!.id}/${s.photo_id}`;
      if (!asked.has(key)) {
        asked.add(key);
        void loadThumb(group!.id, s);
      }
    }
  });

  function original(gid: string, photoId: string): Promise<string> {
    const key = `${gid}/${photoId}`;
    let p = originals.get(key);
    if (!p) {
      p = api.developPreview(info.id, gid, { photo_id: photoId, recipe: null, long_side: PREVIEW_SIDE }, life.signal).then((b) => URL.createObjectURL(b));
      p.catch(() => originals.delete(key));
      originals.set(key, p);
    }
    return p;
  }

  async function render(gid: string, photoId: string, wanted: Recipe) {
    request?.abort();
    const ctrl = (request = new AbortController());
    const key = `${gid}/${photoId}`;
    busy = true;
    try {
      const [before, blob] = await Promise.all([
        original(gid, photoId),
        api.developPreview(info.id, gid, { photo_id: photoId, recipe: wanted, long_side: PREVIEW_SIDE }, ctrl.signal)
      ]);
      const after = URL.createObjectURL(blob);
      // Decoded before the swap, so the picture never flashes empty.
      await Promise.all([before, after].map((src) => Object.assign(new Image(), { src }).decode().catch(() => {})));
      if (ctrl.signal.aborted || life.signal.aborted) return URL.revokeObjectURL(after);
      const old = shown?.after;
      shown = { key, before, after };
      previewError = '';
      await tick();
      if (old) URL.revokeObjectURL(old);
    } catch (e) {
      if (ctrl.signal.aborted || life.signal.aborted) return;
      if (shown && shown.key !== key) {
        URL.revokeObjectURL(shown.after);
        shown = null;
      }
      previewError = `No preview: ${(e as Error).message}`;
    } finally {
      if (request === ctrl) busy = false;
    }
  }

  const wanted = $derived(recipe ? JSON.stringify(recipe) : '');
  $effect(() => {
    const gid = groupId, photoId = photo, body = wanted;
    if (!gid || !photoId || !body) return;
    const t = setTimeout(() => void render(gid, photoId, JSON.parse(body) as Recipe), 120);
    return () => clearTimeout(t);
  });

  function setDraft(next: Draft) {
    if (!group) return;
    saved = '';
    if (sameRecipe(next.matching, group.matching) && sameRecipe(next.look, group.look)) delete drafts[group.id];
    else drafts[group.id] = next;
  }
  const setRecipe = (next: Recipe) => draft && setDraft({ ...draft, [editing]: next });
  const toggleLook = (on: boolean) => group && draft && setDraft({ ...draft, look: on ? (group.look ?? { ...draft.matching }) : null });

  function replace(next: LightGroup) {
    if (view) view.groups = view.groups.map((g) => (g.id === next.id ? next : g));
    delete drafts[next.id];
  }

  async function guarded(work: () => Promise<void>, what: string) {
    saving = true;
    error = '';
    saved = '';
    try {
      await work();
    } catch (e) {
      error = `${what}: ${(e as Error).message}`;
    } finally {
      saving = false;
    }
  }

  const save = () =>
    guarded(async () => {
      if (!group || !draft) return;
      replace(await api.saveLightGroup(info.id, group.id, changes(asSaved(group), draft, presets, level, group.preset)));
      saved = 'Saved. Renditions are made again on the next full pass or preview.';
    }, 'The settings were not saved');

  function reset() {
    if (!group || !confirm(`Reset “${group.name}” to its preset? Its saved adjustments and look are replaced.`)) return;
    const id = group.id;
    void guarded(async () => {
      replace(await api.resetLightGroup(info.id, id));
      saved = 'Reset to the preset. Renditions are made again on the next full pass or preview.';
    }, 'The group was not reset');
  }

  function savePreset() {
    if (!recipe) return;
    const name = prompt('Name of the preset')?.trim();
    if (!name) return;
    const body = { name, kind: editing, recipe: asPreset(recipe, level) };
    void guarded(async () => {
      presets = [...presets, await api.saveDevelopPreset(body)];
    }, 'The preset was not saved');
  }

  // A preset from someone's edit: a sidecar, or an exported photograph with its settings inside.
  let lookInput = $state<HTMLInputElement>();
  function importLook(e: Event) {
    const input = e.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file || !recipe) return;
    void guarded(async () => {
      const { preset, report } = await api.importDevelopPreset(file, editing);
      presets = [...presets, preset];
      setRecipe(applyPreset(preset.recipe, recipe!, level));
      const parts = [`Loaded “${preset.name}”: ${report.read.join(', ') || 'no settings we use'}.`];
      if (report.approximate.length) parts.push(`Approximate: ${report.approximate.join(', ')}.`);
      if (report.skipped.length) parts.push(`Not carried over: ${report.skipped.join(', ')}.`);
      saved = parts.join(' ');
    }, 'The file gave no preset');
  }

  function deletePreset(p: DevelopPreset) {
    if (!confirm(`Delete the preset “${p.name}”?`)) return;
    void guarded(async () => {
      await api.deleteDevelopPreset(p.id);
      presets = presets.filter((x) => x.id !== p.id);
    }, 'The preset was not deleted');
  }

  const count = (n: number) => n.toLocaleString('en-US');
  const thumbImage = (key: string) => (thumbUrls[key] ? `url("${thumbUrls[key]}")` : undefined);
</script>

<div class="dev">
  <Page title="Develop" lede="Settings apply to a whole light group, never to one photograph." full>
    {#snippet actions()}
      {#if group}
        <button class="btn" onclick={() => delete drafts[group.id]} disabled={!dirty || saving}>Discard</button>
        <button class="btn" onclick={reset} disabled={saving}>Reset to the preset</button>
        <button class="btn primary" onclick={save} disabled={!dirty || saving}>Save</button>
      {/if}
    {/snippet}

    {#if error}<Banner ondismiss={() => (error = '')}>{error}</Banner>{/if}
    {#if previewError}<Banner ondismiss={() => (previewError = '')}>{previewError}</Banner>{/if}
    {#if saved}<Banner tone="info" ondismiss={() => (saved = '')}>{saved}</Banner>{/if}

    {#if view && !view.groups.length}
      <EmptyState icon={Images} title="No photographs to develop">
        <p>Light groups appear once the project holds photographs.</p>
        {#snippet actions()}<a class="btn primary" href={`/projects/${info.id}/import`}>Import photographs</a>{/snippet}
      </EmptyState>
    {:else if view && group && draft && recipe}
      <div class="cols">
        <div class="groups">
          <section>
            <h2 class="head">Light groups</h2>
            <div class="list">
              {#each view.groups as g (g.id)}
                <button type="button" class={['group', g.id === groupId && 'on']} aria-pressed={g.id === groupId} onclick={() => (groupId = g.id)}>
                  <b>{g.name}{#if drafts[g.id]}<span class="mark" title="Unsaved changes"> ●<span class="sr">unsaved changes</span></span>{/if}</b>
                  <span class="dim">{g.reduced ? `${count(g.photos)} · JPEG: reduced panel` : `${g.raw ? 'RAW' : 'JPEG'} · ${count(g.photos)}`}</span>
                </button>
              {/each}
            </div>
          </section>
          {#if group.samples.length}
            <section>
              <h2 class="head">Samples, chosen by Recce</h2>
              <div class="samples">
                {#each group.samples as s (s.photo_id)}
                  <button type="button" class={['sample', s.photo_id === photo && 'on']} aria-pressed={s.photo_id === photo} onclick={() => (picked[group.id] = s.photo_id)}>
                    <span class="pic" style:background-image={thumbImage(`${group.id}/${s.photo_id}`)}></span>
                    <span>{s.label}</span>
                  </button>
                {/each}
              </div>
            </section>
          {/if}
        </div>

        <div class="centre">
          <div class="heading">
            <div><b>{title}</b> <span class="dim">{subtitle}</span></div>
            <span class="note">Drag across the photograph to compare</span>
          </div>
          {#if shown}
            <Compare before={shown.before} after={shown.after} {busy} />
          {:else}
            <div class="blank" role="status">{busy ? 'Developing the photograph…' : photo ? 'No preview' : 'This group has no sample photograph'}</div>
          {/if}
          <Panel title="Storage">
            <dl class="kv">
              <dt>Originals, never changed</dt><dd>{formatSize(view.originals_mb)}</dd>
              <dt>Recipes (the settings on this page)</dt><dd>a few KB</dd>
              <dt>Matching copies of this group, a cache that can be made again</dt><dd>{formatSize(group.renditions.matching_mb)} · {count(group.renditions.count)}</dd>
              <dt>Look copies</dt><dd>made when texturing</dd>
            </dl>
          </Panel>
        </div>

        <fieldset class="controls" disabled={saving}>
          <section>
            <h2 class="head">Rendition</h2>
            <div class="seg two">
              <button type="button" aria-pressed={rend === 'matching'} onclick={() => (rend = 'matching')}>Matching<small>geometry</small></button>
              <button type="button" aria-pressed={rend === 'look'} onclick={() => (rend = 'look')}>Look<small>texture and splat colour</small></button>
            </div>
            {#if rend === 'look'}
              <label class="check"><input type="checkbox" checked={!!draft.look} onchange={(e) => toggleLook(e.currentTarget.checked)} /> A separate look for the texture (optional)</label>
            {/if}
            <p class="note">{help}</p>
            {#if group.reduced}<p class="note">JPEG or frames: what the camera clipped or compressed stays lost.</p>{/if}
          </section>

          <section>
            <div class="headrow">
              <h2 class="head">Preset</h2>
              <button type="button" class="btn small" title="From a Lightroom sidecar (.xmp) or a developed photograph that carries its settings" onclick={() => lookInput?.click()}>Load from a file…</button>
              <input type="file" accept=".xmp,.jpg,.jpeg,.tif,.tiff,.dng" hidden bind:this={lookInput} onchange={importLook} />
            </div>
            <Segmented
              label="Preset"
              options={chips.filter((p) => p.system).map((p) => ({ id: p.id, label: SHORT[p.id] ?? p.name, title: p.name }))}
              more={chips.filter((p) => !p.system).map((p) => ({ id: p.id, label: p.name }))}
              moreLabel="Yours"
              value={active?.id ?? null}
              onchange={(id) => { const p = chips.find((x) => x.id === id); if (p) setRecipe(applyPreset(p.recipe, recipe, level)); }}
            />
            <div class="presetacts">
              <span class="faint">{active ? active.name : 'Custom: no preset matches these settings'}</span>
              {#if active && !active.system}<button type="button" class="btn small" onclick={() => deletePreset(active)}>Delete</button>{/if}
              <button type="button" class="btn small" onclick={savePreset}>Save as a preset…</button>
            </div>
          </section>

          <section>
            <h2 class="head">Basics</h2>
            {#each TONE_SLIDERS as s (s.key)}
              <Slider label={s.label} icon={ICONS[s.key]} color={TINTS[s.key]} min={s.min} max={s.max} value={recipe[s.key]} onchange={(v) => setRecipe({ ...recipe, [s.key]: v })} />
            {/each}
          </section>

          {#if rend === 'look' && draft.look}
            <section>
              <h2 class="head">Tone by channel (look only)</h2>
              <div class="seg three">
                {#each RANGE_NAMES as name, i (name)}
                  <button type="button" aria-pressed={range === i} onclick={() => (range = i)}>
                    <Icon of={RANGE_ICONS[i]} size={14} />{name}{#if rangeChanged(recipe.grade, i)}<span class="mark" aria-hidden="true"> ●</span><span class="sr">, changed</span>{/if}
                  </button>
                {/each}
              </div>
              {#each CHANNELS as c, i (c.label)}
                <Slider label={c.label} min={-1} max={1} color={c.color} value={recipe.grade[gradeIndex(range, i)]} onchange={(v) => setRecipe(withGrade(recipe, range, i, v))} />
              {/each}
              <p class="note">One tonal range at a time. Red and blue up together is magenta. A dot marks a range that is changed.</p>
            </section>
          {/if}
        </fieldset>
      </div>
    {:else if !error}
      <p class="note" role="status">Loading the light groups…</p>
    {/if}
  </Page>
</div>

<style>
  .dev { display: contents; }
  /* One height for every control on this page. */
  .dev :global(.btn) { height: 36px; }
  .cols { display: grid; grid-template-columns: minmax(190px, 240px) minmax(0, 1fr) minmax(300px, 360px); gap: var(--sp-5); align-items: start; }
  .groups, .centre, .controls { display: grid; gap: var(--sp-4); min-width: 0; align-content: start; }
  .controls { border: 0; margin: 0; padding: 0; }
  section { display: grid; gap: var(--sp-2); min-width: 0; align-content: start; }
  .head { font-size: var(--fs-xs); letter-spacing: .08em; text-transform: uppercase; color: var(--text-faint); }
  .headrow { display: flex; justify-content: space-between; align-items: center; gap: var(--sp-2); }
  .list { display: grid; gap: var(--sp-2); }
  .group { display: grid; gap: 2px; text-align: left; padding: var(--sp-3); border-radius: var(--r-2); border: 1px solid var(--border); background: var(--bg-raised); cursor: pointer; }
  .group b { font-weight: 600; overflow-wrap: anywhere; }
  .group.on { border-color: var(--accent); background: var(--accent-soft); }
  .group.on .dim { color: var(--text); }
  .samples { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-2); }
  .sample { display: grid; gap: 2px; padding: 0; border: 0; background: none; cursor: pointer; text-align: left; font-size: var(--fs-xs); color: var(--text-dim); }
  .sample.on { color: var(--text); }
  .pic { display: block; aspect-ratio: 3 / 2; border-radius: var(--r-1); border: 2px solid transparent; background: var(--bg-field) center / cover no-repeat; }
  .sample.on .pic { border-color: var(--accent); }
  .heading { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: var(--sp-2); }
  .blank { aspect-ratio: 3 / 2; display: grid; place-items: center; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-raised); color: var(--text-dim); }
  .centre :global(.sec) { background: var(--bg-raised); border: 1px solid var(--border); border-radius: var(--r-3); }
  .centre :global(.kv) { grid-template-columns: minmax(0, 1fr) auto; }
  .centre dd { white-space: nowrap; }
  .seg { display: grid; gap: 2px; padding: 2px; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-field); }
  .seg.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .seg.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .seg button { height: 36px; display: flex; flex-direction: column; justify-content: center; align-items: center; border: 0; border-radius: var(--r-2); background: transparent; color: var(--text-dim); cursor: pointer; font-weight: 500; line-height: 1.15; }
  .seg.three button { flex-direction: row; gap: 3px; font-size: var(--fs-sm); }
  .seg small { font-weight: 400; }
  .seg button[aria-pressed="true"] { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
  .check { display: flex; gap: var(--sp-2); align-items: center; height: 36px; }
  .check input { width: 18px; height: 18px; accent-color: var(--accent); }
  .presetacts { display: flex; align-items: center; gap: var(--sp-2); margin-top: var(--sp-2); font-size: var(--fs-sm); }
  .presetacts .faint { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mark { color: var(--new-ink); }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  @media (max-width: 1100px) {
    .cols { grid-template-columns: minmax(170px, 220px) minmax(0, 1fr); }
    .controls { grid-column: 1 / -1; }
  }
  @media (max-width: 700px) {
    .cols { grid-template-columns: minmax(0, 1fr); }
    .samples { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .seg small { display: none; }
  }
</style>
