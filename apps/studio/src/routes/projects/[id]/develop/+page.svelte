<script lang="ts">
  // Develop: per light group, the neutral rendition geometry reads (white balance and exposure) and
  // an optional look for the texture, compared with the photograph as imported.
  import { onMount, tick } from 'svelte';
  import { beforeNavigate } from '$app/navigation';
  import { page } from '$app/state';
  import { api, type Balance, type PhotoInfo, type DevelopPreset, type DevelopSample, type DevelopView, type KelvinTint, type LightGroup, type Recipe } from '#lib/api.ts';
  import { projectInfo } from '#lib/projectContext.svelte.ts';
  import { clearFrame, frame, prefs, toggleSection } from '#lib/frame.svelte.ts';
  import { thumbCache } from '#lib/thumbs.ts';
  import {
    CHANNELS, CURVE_CHANNELS, HSL_BANDS, HSL_MODES, KELVIN, POSITIONS, RANGE_NAMES, SHIFT_SLIDERS, STARTING_POINTS, TINT, TONE_SLIDERS,
    applyPreset, asPreset, basicsSummary, changes, curveSummary, formatSize, formatTint, formatValue, gradeIndex, gradeSummary,
    hslSummary, identityCurve, isIdentity, kelvinToPosition, matchingPreset, measuredExposure, positionToKelvin, presetLight, rangeChanged,
    sameRecipe, startingPoint, withDefaults, withGrade, withHsl, withRecipe, type CurveKey, type Draft, type HslMode,
    type Rendition
  } from '#lib/develop.ts';
  import Page from '#lib/ui/Page.svelte';
  import Panel from '#lib/ui/Panel.svelte';
  import Banner from '#lib/ui/Banner.svelte';
  import EmptyState from '#lib/ui/EmptyState.svelte';
  import Slider from '#lib/ui/Slider.svelte';
  import FieldSlider from '#lib/ui/FieldSlider.svelte';
  import Section from '#lib/ui/Section.svelte';
  import Curve from '#lib/ui/Curve.svelte';
  import Segmented from '#lib/ui/Segmented.svelte';
  import Histogram from '#lib/ui/Histogram.svelte';
  import ChartBar from 'phosphor-svelte/lib/ChartBarIcon';
  import type { Component } from 'svelte';
  import Thermometer from 'phosphor-svelte/lib/ThermometerIcon';
  import Drop from 'phosphor-svelte/lib/DropIcon';
  import Sun from 'phosphor-svelte/lib/SunIcon';
  import SunDim from 'phosphor-svelte/lib/SunDimIcon';
  import Moon from 'phosphor-svelte/lib/MoonIcon';
  import CircleHalf from 'phosphor-svelte/lib/CircleHalfIcon';
  import Palette from 'phosphor-svelte/lib/PaletteIcon';
  import Waves from 'phosphor-svelte/lib/WavesIcon';
  import Lightbulb from 'phosphor-svelte/lib/LightbulbIcon';
  import MoonStars from 'phosphor-svelte/lib/MoonStarsIcon';
  import MagicWand from 'phosphor-svelte/lib/MagicWandIcon';
  import SlidersHorizontal from 'phosphor-svelte/lib/SlidersHorizontalIcon';
  import BezierCurve from 'phosphor-svelte/lib/BezierCurveIcon';
  import Swatches from 'phosphor-svelte/lib/SwatchesIcon';
  import CirclesThree from 'phosphor-svelte/lib/CirclesThreeIcon';
  import Eyedropper from 'phosphor-svelte/lib/EyedropperIcon';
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
  const ICONS: Record<string, Component> = { temperature: Thermometer, tint: Drop, exposure: Sun, contrast: CircleHalf, highlights: SunDim, shadows: Moon, whites: Lightbulb, blacks: MoonStars, saturation: Palette, red: Waves, dehaze: CloudFog };
  const TINTS: Record<string, string> = { temperature: 'var(--new-ink)', tint: 'var(--phase-colour)', exposure: 'var(--warn)', contrast: 'var(--text-dim)', highlights: 'var(--new-ink)', shadows: 'var(--phase-geometry)', whites: 'var(--text)', blacks: 'var(--text-faint)', saturation: 'var(--accent)', red: 'var(--ch-red)', dehaze: 'var(--truth)' };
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
  // The shown photograph's own facts, for the panel under it.
  let facts = $state<PhotoInfo | null>(null);
  const exposure = $derived(
    facts
      ? [facts.focal_mm && `${facts.focal_mm} mm`, facts.aperture && `f/${facts.aperture}`, facts.shutter, facts.iso && `ISO ${facts.iso}`].filter(
          (v): v is string => !!v
        )
      : []
  );
  $effect(() => {
    const gid = group?.id, pid = photo;
    facts = null;
    if (!gid || !pid) return;
    const ctl = new AbortController();
    api.photoInfo(info.id, gid, pid, ctl.signal).then((f) => (facts = f)).catch(() => undefined);
    return () => ctl.abort();
  });
  const asSaved = (g: LightGroup): Draft => ({ matching: withDefaults(g.matching), look: g.look ? withDefaults(g.look) : null });
  const draft = $derived(group ? (drafts[group.id] ?? asSaved(group)) : null);
  // Without a look of its own, the look shows matching; the first change makes one.
  const recipeOf = (d: Draft, which: Rendition) => (which === 'look' ? (d.look ?? d.matching) : d.matching);
  const recipe = $derived(draft ? recipeOf(draft, rend) : null);
  // What exposure counts as unchanged: the group's measured one, and for a look the group's.
  const level = $derived(!group || !draft ? 0 : rend === 'look' ? draft.matching.exposure : measuredExposure(group));
  const active = $derived(recipe && draft ? matchingPreset(recipe, presets, draft.matching.exposure, group?.preset) : null);
  const dirty = $derived(!!group && !!drafts[group.id]);
  const asShotInfo = $derived(group?.white_balance ?? null);
  const lookOnly = (why: string) => (rend === 'look' ? '' : why);
  const COLOUR_WHY = 'Grading changes features; it applies to the look';
  const isOpen = (id: string) => prefs.developOpen.includes(id);

  let curveKey = $state<CurveKey>('curve');
  let hslMode = $state<HslMode>('hue');
  const curveChannel = $derived(CURVE_CHANNELS.find((c) => c.id === curveKey)!);

  // Temperature and tint: the server turns them into the recipe's multipliers. `known` remembers
  // what each set of multipliers means, since the recipe holds only those.
  let known = $state<Record<string, Balance>>({});
  let pending = $state<Record<string, KelvinTint>>({});
  const jobs = new Map<string, { timer: ReturnType<typeof setTimeout>; ctrl: AbortController; run: () => Promise<void> }>();
  const wbKey = (gid: string, wb: number[]) => `${gid}|${wb.map((v) => v.toFixed(4)).join(',')}`;

  const balance = $derived.by((): Balance | null => {
    if (!group || !recipe || !asShotInfo) return null;
    const waiting = pending[`${group.id}|${rend}`];
    if (waiting) return waiting;
    if (!recipe.wb) return asShotInfo.as_shot;
    const found = known[wbKey(group.id, recipe.wb)];
    if (found) return found;
    const same = (wb: number[] | null | undefined) => !!wb && wbKey(group!.id, wb) === wbKey(group!.id, recipe!.wb!);
    if (same(group.matching.wb)) return asShotInfo;
    // A look saved with its own white balance carries its own Kelvin and tint.
    return asShotInfo.look && same(group.look?.wb) ? asShotInfo.look : null;
  });
  // The multipliers say more than Kelvin and tint can: shown as they are, until a slider is moved.
  const beyond = $derived(!!balance?.out_of_range);
  const startAt = $derived(asShotInfo && !beyond ? startingPoint(balance, asShotInfo.as_shot) : 'custom');
  const wbSummary = $derived.by(() => {
    if (!recipe) return '';
    if (beyond) return 'custom multipliers';
    if (asShotInfo) return balance ? `${Math.round(balance.kelvin)} K · ${formatTint(balance.tint)}` : 'custom';
    if (recipe.temperature || recipe.tint) return `${formatValue(recipe.temperature)} · ${formatValue(recipe.tint)}`;
    return recipe.wb ? 'picked neutral' : 'as shot';
  });

  function draftOf(gid: string): Draft | null {
    const g = view?.groups.find((x) => x.id === gid);
    return g ? (drafts[gid] ?? asSaved(g)) : null;
  }
  function putBalance(gid: string, which: Rendition, wb: [number, number, number] | null, means: Balance | null) {
    if (wb && means) known[wbKey(gid, wb)] = means;
    const d = draftOf(gid);
    if (d) setDraft(withRecipe(d, which, { ...recipeOf(d, which), wb }), gid);
  }
  function cancelBalance(match: string) {
    for (const [key, job] of jobs) {
      if (!key.startsWith(match)) continue;
      clearTimeout(job.timer);
      job.ctrl.abort();
      jobs.delete(key);
      delete pending[key];
    }
  }
  function setBalance(next: Partial<KelvinTint>) {
    if (!group || !asShotInfo) return;
    const gid = group.id, which = rend, key = `${gid}|${which}`;
    const base = balance ?? asShotInfo;
    const target = { kelvin: next.kelvin ?? base.kelvin, tint: next.tint ?? base.tint };
    cancelBalance(key);
    pending[key] = target;
    saved = '';
    const ctrl = new AbortController();
    let started: Promise<void> | null = null;
    const run = () =>
      (started ??= api.developWhiteBalance(info.id, gid, target, ctrl.signal).then(
        (got) => {
          if (ctrl.signal.aborted || life.signal.aborted) return;
          jobs.delete(key);
          delete pending[key];
          putBalance(gid, which, got.wb, { kelvin: got.kelvin, tint: got.tint });
        },
        (e) => {
          if (ctrl.signal.aborted || life.signal.aborted) return;
          jobs.delete(key);
          delete pending[key];
          error = `The white balance was not computed: ${(e as Error).message}`;
        }
      ));
    jobs.set(key, { timer: setTimeout(() => void run(), 150), ctrl, run });
  }
  function startFrom(id: string) {
    const to = id === 'as-shot' ? asShotInfo?.as_shot : STARTING_POINTS.find((p) => p.id === id);
    if (to) setBalance({ kelvin: to.kelvin, tint: to.tint });
  }

  // The eyedropper: armed for one click on the photograph.
  let armed = $state(false);
  let noPicker = $state<Record<string, boolean>>({});
  let centre = $state<HTMLElement>();
  function arm() {
    armed = !armed;
    if (armed) centre?.querySelector('.compare')?.scrollIntoView({ block: 'nearest' });
  }
  async function pickNeutral(x: number, y: number) {
    armed = false;
    if (!group || !shown) return;
    const gid = group.id, which = rend, reduced = !asShotInfo;
    const photoId = shown.key.slice(gid.length + 1);
    cancelBalance(`${gid}|${which}`);
    saved = '';
    try {
      const got = await api.developPickNeutral(info.id, gid, { photo_id: photoId, x, y }, life.signal);
      putBalance(gid, which, got.wb, got.kelvin === null || got.tint === null ? null : { ...got, kelvin: got.kelvin, tint: got.tint });
    } catch (e) {
      if (life.signal.aborted) return;
      if (reduced && (e as { status?: number }).status === 422) noPicker[gid] = true;
      error = `No neutral was picked: ${(e as Error).message}`;
    }
  }
  $effect(() => {
    void groupId, photo, rend;
    armed = false;
  });

  const title = $derived(rend === 'matching' ? 'Matching rendition' : draft?.look ? 'Look rendition' : 'Look: same as matching');
  const subtitle = $derived(rend === 'matching' ? 'what COLMAP and the dense stages read' : 'what the texture and the splat are painted from');
  const help = $derived(
    rend === 'matching'
      ? 'One white balance and one exposure for every photograph of the group. Presets, tones and colour are a look: they never change what geometry reads.'
      : draft?.look
        ? 'Changes colour on the model only. Change it later and Recce paints the texture again; the geometry stays.'
        : 'Off: the texture is painted from the matching rendition. Choose a preset or change a setting to make a look.'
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
      // A link from the Library names a group and a photograph of it.
      const asked = page.url.searchParams;
      const from = d.value.groups.find((g) => g.id === asked.get('group'));
      const one = asked.get('photo');
      if (from && one) picked[from.id] = one;
      groupId = (from ?? d.value.groups[0])?.id ?? '';
    } else error = `The light groups did not load: ${(d.reason as Error).message}`;
  }

  onMount(() => {
    void load();
    return () => {
      life.abort();
      request?.abort();
      cancelBalance('');
      thumbs.dispose();
      for (const u of originals.values()) void u.then(URL.revokeObjectURL, () => {});
      for (const u of ownThumbs) URL.revokeObjectURL(u);
      if (shown) URL.revokeObjectURL(shown.after);
      clearFrame();
    };
  });

  beforeNavigate((nav) => {
    if ((Object.keys(drafts).length || Object.keys(pending).length) && (nav.type === 'leave' || !confirm('Discard the unsaved develop settings?'))) nav.cancel();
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

  function setDraft(next: Draft, gid = groupId) {
    const g = view?.groups.find((x) => x.id === gid);
    if (!g) return;
    saved = '';
    if (sameRecipe(next.matching, g.matching) && sameRecipe(next.look, g.look)) delete drafts[g.id];
    else drafts[g.id] = next;
  }
  const setRecipe = (next: Recipe) => draft && setDraft(withRecipe(draft, rend, next));
  function choosePreset(p: DevelopPreset) {
    if (!draft) return;
    setRecipe(applyPreset(p.recipe, draft.matching, draft.matching.exposure));
    const light = presetLight(p);
    if (light && asShotInfo) setBalance(light);
    else if (light) saved = `“${p.name}” states its white balance in Kelvin, which applies to RAW photographs only.`;
  }
  const toggleLook = (on: boolean) => group && draft && setDraft({ ...draft, look: on ? withDefaults(group.look ?? draft.matching) : null });

  function discard() {
    if (!group) return;
    cancelBalance(`${group.id}|`);
    delete drafts[group.id];
  }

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
      if (!group) return;
      const g = group;
      // A temperature just typed is part of what is saved.
      await Promise.all([...jobs].filter(([key]) => key.startsWith(`${g.id}|`)).map(([, job]) => (clearTimeout(job.timer), job.run())));
      const d = draftOf(g.id);
      if (!d || !drafts[g.id]) return;
      replace(await api.saveLightGroup(info.id, g.id, changes(asSaved(g), d, presets, g.preset)));
      saved = 'Saved. Renditions are made again on the next full pass or preview.';
    }, 'The settings were not saved');

  function reset() {
    if (!group || !confirm(`Reset “${group.name}” to its preset? Its saved adjustments and look are replaced.`)) return;
    const id = group.id;
    cancelBalance(`${id}|`);
    void guarded(async () => {
      replace(await api.resetLightGroup(info.id, id));
      saved = 'Reset to the preset. Renditions are made again on the next full pass or preview.';
    }, 'The group was not reset');
  }

  function savePreset() {
    if (!recipe || !draft) return;
    const name = prompt('Name of the preset')?.trim();
    if (!name) return;
    const body = { name, kind: 'look' as const, recipe: asPreset(recipe, draft.matching.exposure) };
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
      const { preset, report } = await api.importDevelopPreset(file, 'look');
      presets = [...presets, preset];
      choosePreset(preset);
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

<svelte:window onkeydown={(e) => e.key === 'Escape' && (armed = false)} />

<div class="dev">
  <Page title="Develop" lede="Settings apply to a whole light group, never to one photograph." full>
    {#snippet actions()}
      {#if group}
        <button class="btn" onclick={discard} disabled={(!dirty && !Object.keys(pending).length) || saving}>Discard</button>
        <button class="btn" onclick={reset} disabled={saving}>Reset to the preset</button>
        <button class="btn primary" onclick={save} disabled={(!dirty && !Object.keys(pending).length) || saving}>Save</button>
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

        <div class="centre" bind:this={centre}>
          <div class="heading">
            <div><b>{title}</b> <span class="dim">{subtitle}</span></div>
            <span class="note" role="status">{armed ? 'Click something that should be grey' : 'Drag across the photograph to compare'}</span>
          </div>
          {#if shown}
            <Compare before={shown.before} after={shown.after} {busy} onpick={armed ? pickNeutral : undefined} />
          {:else}
            <div class="blank" role="status">{busy ? 'Developing the photograph…' : photo ? 'No preview' : 'This group has no sample photograph'}</div>
          {/if}
          <div class="under">
            <Panel title="Photograph" meta={facts?.name ?? ''}>
              {#if facts}
                <ul class="facts">
                  <li><b>{facts.width} × {facts.height}</b> pixels · <b>{facts.megapixels}</b> MP · {facts.format}{facts.raw ? ' (RAW)' : ''} · {formatSize(facts.bytes / 1e6)}</li>
                  {#if facts.camera || facts.lens}<li><b>{facts.camera ?? 'Camera unknown'}</b>{facts.lens ? ` · ${facts.lens}` : ''}</li>{/if}
                  {#if exposure.length}<li>{#each exposure as part, k (part)}{#if k}{' · '}{/if}<b>{part}</b>{/each}</li>{/if}
                  {#if facts.taken}<li>Taken <b>{facts.taken.replace('T', ' ')}</b></li>{/if}
                </ul>
              {:else}
                <p class="note">{photo ? 'Reading the photograph…' : 'No photograph shown.'}</p>
              {/if}
            </Panel>
            <Panel title="Storage">
              <ul class="facts">
                <li><b>{formatSize(view.originals_mb)}</b> originals, never changed</li>
                <li><b>{formatSize(group.renditions.matching_mb)}</b> in {count(group.renditions.count)} matching copies: a cache, made again when needed</li>
                <li><b>A few KB</b> of recipes: the settings on this page</li>
                <li><b>None kept</b> for the look: made when texturing</li>
              </ul>
            </Panel>
          </div>
        </div>

        <fieldset class="controls" disabled={saving}>
          <Section title="Histogram" icon={ChartBar} color="var(--accent)" summary="developed" open={isOpen('histogram')} ontoggle={() => toggleSection('histogram')}>
            {#if shown}<Histogram src={shown.after} label="Histogram of the developed photograph" />{:else}<p class="note">No photograph shown.</p>{/if}
          </Section>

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

          <Section title="Preset" icon={MagicWand} color="var(--phase-geometry)" summary={active?.name ?? 'custom'} reason={lookOnly('A preset is a look; choose Look to use one')} open={isOpen('preset')} ontoggle={() => toggleSection('preset')}>
            <Segmented
              label="Preset"
              options={presets.filter((p) => p.system).map((p) => ({ id: p.id, label: SHORT[p.id] ?? p.name, title: p.name }))}
              more={presets.filter((p) => !p.system).map((p) => ({ id: p.id, label: p.name }))}
              moreLabel="Yours"
              value={active?.id ?? null}
              onchange={(id) => { const p = presets.find((x) => x.id === id); if (p) choosePreset(p); }}
            />
            {#if !active}
              <span class="faint presetname">Custom: no preset matches these settings</span>
            {:else if SHORT[active.id]}
              <span class="faint presetname">{active.name}</span>
            {/if}
            <div class="presetacts">
              <button type="button" class="btn small" title="From a Lightroom sidecar (.xmp) or a developed photograph that carries its settings" onclick={() => lookInput?.click()}>Load from a file…</button>
              <input type="file" accept=".xmp,.jpg,.jpeg,.tif,.tiff,.dng" hidden bind:this={lookInput} onchange={importLook} />
              <button type="button" class="btn small" onclick={savePreset}>Save as a preset…</button>
              {#if active && !active.system}<button type="button" class="btn small" onclick={() => deletePreset(active)}>Delete</button>{/if}
            </div>
          </Section>

          <Section title="White balance" icon={Thermometer} color="var(--new-ink)" summary={wbSummary} open={isOpen('white-balance')} ontoggle={() => toggleSection('white-balance')}>
            {#if asShotInfo}
              <select class="input menu" aria-label="White balance starting point" value={startAt} onchange={(e) => startFrom(e.currentTarget.value)}>
                <option value="as-shot">As shot · {Math.round(asShotInfo.as_shot.kelvin)} K</option>
                {#each STARTING_POINTS as p (p.id)}<option value={p.id}>{p.label} · {p.kelvin} K</option>{/each}
                <option value="custom" disabled>Custom</option>
              </select>
              <FieldSlider
                label="Temperature" icon={Thermometer} color="var(--new-ink)" track="var(--grad-temperature)"
                value={balance && !beyond ? Math.round(balance.kelvin) : null} min={KELVIN.min} max={KELVIN.max} step={KELVIN.step}
                position={kelvinToPosition(balance?.kelvin ?? asShotInfo.as_shot.kelvin)} positions={{ min: 0, max: POSITIONS }}
                valueAt={positionToKelvin} onchange={(kelvin) => setBalance({ kelvin })}
              />
              <FieldSlider
                label="Tint" icon={Drop} color="var(--phase-colour)" track="var(--grad-tint)"
                value={balance && !beyond ? Math.round(balance.tint) : null} min={TINT.min} max={TINT.max} step={TINT.step}
                position={balance?.tint ?? asShotInfo.as_shot.tint} positions={TINT}
                valueAt={(v) => v} onchange={(tint) => setBalance({ tint })}
              />
            {/if}
            {#if beyond}
              <p class="note">These multipliers are beyond what temperature and tint can say. Moving either slider replaces them.</p>
            {/if}
            {#if (!asShotInfo && (group.reduced || rend === 'look')) || recipe.temperature || recipe.tint}
              <!-- On RAW these show only when a preset or an imported file set a shift. -->
              {#each SHIFT_SLIDERS as s (s.key)}
                <Slider label={asShotInfo ? (s.key === 'tint' ? 'Tint shift' : 'Temp. shift') : s.label} icon={ICONS[s.key]} color={TINTS[s.key]} min={s.min} max={s.max} value={recipe[s.key]} onchange={(v) => setRecipe({ ...recipe, [s.key]: v })} />
              {/each}
            {/if}
            {#if !noPicker[group.id]}
              <button type="button" class={['btn', 'picker', armed && 'primary']} aria-pressed={armed} disabled={!shown} title="Click something in the photograph that should be grey (Escape cancels)" onclick={arm}>
                <Icon of={Eyedropper} size={16} on={armed} />Pick a neutral
              </button>
            {/if}
            {#if !asShotInfo && recipe.wb}
              <button type="button" class="btn" onclick={() => setRecipe({ ...recipe, wb: null })}>Back to as shot</button>
            {/if}
            {#if recipe.wb}<span class="mono faint" title="Red, green and blue multipliers">× {recipe.wb.map((v) => v.toFixed(3)).join('  ')}</span>{/if}
          </Section>

          <Section title="Basics" icon={SlidersHorizontal} color="var(--warn-ink)" summary={basicsSummary(recipe, level)} open={isOpen('basics')} ontoggle={() => toggleSection('basics')}>
            {#each TONE_SLIDERS.filter((t) => rend === 'look' || t.key === 'exposure') as s (s.key)}
              <Slider label={s.label} icon={ICONS[s.key]} color={TINTS[s.key]} min={s.min} max={s.max} value={recipe[s.key]} onchange={(v) => setRecipe({ ...recipe, [s.key]: v })} />
            {/each}
            {#if rend === 'matching'}<p class="note">The other tones change what geometry reads; they apply to the look.</p>{/if}
          </Section>

          <Section title="Tone curve" icon={BezierCurve} color="var(--phase-input)" summary={curveSummary(recipe)} reason={lookOnly('Curves change features; they apply to the look')} open={isOpen('curve')} ontoggle={() => toggleSection('curve')}>
            <Segmented label="Curve channel" options={CURVE_CHANNELS.map((c) => ({ id: c.id, label: c.label }))} value={curveKey} onchange={(id) => (curveKey = id as CurveKey)} />
            <Curve
              label={curveChannel.label}
              color={curveChannel.color}
              points={recipe[curveKey]}
              others={CURVE_CHANNELS.filter((c) => c.id !== curveKey).map((c) => ({ points: recipe[c.id], color: c.color }))}
              onchange={(points) => setRecipe({ ...recipe, [curveKey]: points })}
            />
            <button type="button" class="btn" disabled={isIdentity(recipe[curveKey])} onclick={() => setRecipe({ ...recipe, [curveKey]: identityCurve() })}>Reset {curveChannel.label}</button>
          </Section>

          <Section title="HSL" icon={Swatches} color="var(--phase-colour)" summary={hslSummary(recipe)} reason={lookOnly(COLOUR_WHY)} open={isOpen('hsl')} ontoggle={() => toggleSection('hsl')}>
            <Segmented label="HSL property" options={HSL_MODES.map((m) => ({ id: m.id, label: m.label }))} value={hslMode} onchange={(id) => (hslMode = id as HslMode)} />
            {#each HSL_BANDS as band, i (band)}
              <Slider label={band} swatch color="var(--hsl-{band.toLowerCase()})" min={-1} max={1} value={recipe.hsl[hslMode][i]} onchange={(v) => setRecipe(withHsl(recipe, hslMode, i, v))} />
            {/each}
          </Section>

          <Section title="Tone by channel" icon={CirclesThree} color="var(--phase-deliver)" summary={gradeSummary(recipe)} reason={lookOnly(COLOUR_WHY)} open={isOpen('tone')} ontoggle={() => toggleSection('tone')}>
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
          </Section>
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
  .under { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-3); align-items: start; }
  .facts { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--sp-2); font-size: var(--fs-sm); color: var(--text-dim); }
  .facts b { color: var(--text); font-weight: 600; font-family: var(--mono); margin-right: 2px; }
  @media (max-width: 900px) { .under { grid-template-columns: minmax(0, 1fr); } }
  .seg { display: grid; gap: 2px; padding: 2px; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-field); }
  .seg.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .seg.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .seg button { height: 36px; display: flex; flex-direction: column; justify-content: center; align-items: center; border: 0; border-radius: var(--r-2); background: transparent; color: var(--text-dim); cursor: pointer; font-weight: 500; line-height: 1.15; }
  .seg.three button { flex-direction: row; gap: 3px; font-size: var(--fs-sm); }
  .seg small { font-weight: 400; }
  .seg button[aria-pressed="true"] { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
  .check { display: flex; gap: var(--sp-2); align-items: center; height: 36px; }
  .check input { width: 18px; height: 18px; accent-color: var(--accent); }
  .presetname { font-size: var(--fs-sm); overflow-wrap: anywhere; }
  .presetacts { display: flex; flex-wrap: wrap; gap: var(--sp-2); }
  .presetacts .btn { flex: 1 0 auto; }
  .menu { height: 36px; width: 100%; }
  .picker[aria-pressed="true"] { color: var(--accent-ink); }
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
