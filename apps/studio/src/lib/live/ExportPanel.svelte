<script lang="ts">
  // The full pass's model as files: for other tools (OBJ, PLY, GLB) and for a 3D printer (STL,
  // 3MF with colour), prepared by the Studio (recon.export).
  import { api, type ModelExportReport } from '../api.ts';
  import type { ProjectStore } from '../project.svelte.ts';
  import Panel from '../ui/Panel.svelte';
  import Segmented from '../ui/Segmented.svelte';
  import { RATIOS, parseRatio, trueSize } from '../trueSize.ts';
  import Icon from '../Icon.svelte';
  import ProductIcon from '../ProductIcon.svelte';
  import DownloadSimple from 'phosphor-svelte/lib/DownloadSimpleIcon';

  let { store, placed = false, covers = '' }: { store: ProjectStore; placed?: boolean; covers?: string } = $props();
  const plain = [
    { id: 'obj', label: 'OBJ', note: 'with textures: Blender, Sketchfab, most tools' },
    { id: 'glb', label: 'GLB', note: 'one file, textures inside' },
    { id: 'ply', label: 'PLY', note: 'colour per point' }
  ];
  const print = [
    { id: 'stl', label: 'STL', note: 'shape only: every slicer' },
    { id: '3mf', label: '3MF', note: 'with colour: multi-colour printers' }
  ];
  const fills = [
    { id: 'shell', label: 'Shell', note: 'the surface as a wall on a base: rooms, structures, wrecks' },
    { id: 'down', label: 'Solid to the base', note: 'reefs, seabeds, terrain' },
    { id: 'enclosed', label: 'Solid object', note: 'things photographed all round' }
  ];
  let open = $state(false);
  let formats = $state<string[]>(['obj']);
  let size = $state(150);
  let mode = $state<'fit' | 'true'>('fit');
  let ratioText = $state('20');
  let fill = $state('shell');
  let wall = $state(2);
  let bed = $state('');
  let busy = $state(false);
  let error = $state('');
  let report = $state<ModelExportReport | null>(null);
  const printing = $derived(formats.some((f) => f === 'stl' || f === '3mf'));
  const hasCloud = $derived(!!store.datasheet?.products?.some((p) => p.kind === 'points' && p.path));
  const cloud = $derived(hasCloud && formats.includes('points'));
  const sized = $derived(printing || cloud);
  const NO_SIZE = 'The size is unknown: measure a known distance first.';
  const known = $derived(store.factor !== null);
  const trueMode = $derived(mode === 'true' && known);
  const ratio = $derived(parseRatio(ratioText));
  const preview = $derived(
    trueMode ? trueSize(store.datasheet?.mesh as { bbox_min?: number[]; bbox_max?: number[] } | undefined, store.factor, ratio, bed, fill === 'shell' ? wall : 0) : null
  );
  const unready = $derived(trueMode && ((sized && ratio === null) || (printing && !!preview?.problem)));

  function toggle(id: string) {
    formats = formats.includes(id) ? formats.filter((x) => x !== id) : [...formats, id];
  }
  async function run(e: Event) {
    e.preventDefault();
    error = '';
    report = null;
    busy = true;
    try {
      const asked = formats.filter((f) => f !== 'points' || hasCloud);
      report = await api.modelExport(store.id, { formats: asked, ...(sized && trueMode ? { scale_ratio: ratio! } : { size_mm: size }), fill, wall_mm: wall, bed_mm: bed.trim() || undefined }, (said) => (error = `The export was not downloaded: ${said}`));
    } catch (err) {
      error = `No export: ${(err as Error).message}`;
    } finally {
      busy = false;
    }
  }
</script>

<Panel title="Export">
  {#if open}
    <form class="form" onsubmit={run}>
      <fieldset>
        <legend>For other tools</legend>
        {#each plain as f (f.id)}
          <label class="opt"><input type="checkbox" checked={formats.includes(f.id)} onchange={() => toggle(f.id)} /> <b>{f.label}</b> <span class="faint">{f.note}</span></label>
        {/each}
        {#if hasCloud}
          <label class="opt"><input type="checkbox" checked={formats.includes('points')} onchange={() => toggle('points')} /> <ProductIcon name="points" size={14} /><b>Point cloud PLY</b> <span class="faint">every dense point, in the model's units</span></label>
          {#if cloud && !printing}
            <label class="opt"><input type="checkbox" disabled={!known} checked={trueMode} onchange={() => (mode = trueMode ? 'fit' : 'true')} /> Points in millimetres at scale 1:N</label>
            {#if !known}<p class="note">{NO_SIZE}</p>{/if}
            {#if trueMode}
              <label class="field">Scale 1:N<input class="input" inputmode="numeric" bind:value={ratioText} aria-invalid={ratio === null} /></label>
              {#if ratio === null}<p class="note err">A whole number from 1 to 10000.</p>{/if}
            {/if}
          {/if}
        {/if}
      </fieldset>
      <fieldset>
        <legend>For a 3D printer</legend>
        {#each print as f (f.id)}
          <label class="opt"><input type="checkbox" checked={formats.includes(f.id)} onchange={() => toggle(f.id)} /> <b>{f.label}</b> <span class="faint">{f.note}</span></label>
        {/each}
        {#if printing}
          <Segmented
            label="Print size"
            options={[
              { id: 'fit', label: 'Fit to a size', title: 'The longest side as you say' },
              { id: 'true', label: 'At scale 1:N', title: known ? 'The real size divided by N' : NO_SIZE, disabled: !known }
            ]}
            value={trueMode ? 'true' : 'fit'}
            onchange={(id) => (mode = id as 'fit' | 'true')}
          />
          {#if !known}<p class="note">{NO_SIZE}</p>{/if}
          {#if trueMode}
            <label class="field">Scale 1:N
              <input class="input" inputmode="numeric" list="print-ratios" bind:value={ratioText} aria-invalid={ratio === null} />
              <datalist id="print-ratios">{#each RATIOS as n (n)}<option value={n}></option>{/each}</datalist>
            </label>
            {#if ratio === null}<p class="note err">A whole number from 1 to 10000.</p>{/if}
            {#if preview}<p class="note dims" aria-live="polite">{preview.text}</p>{/if}
            {#if preview?.problem}<p class="note err">{preview.problem}</p>{/if}
          {:else}
            <label class="field">Longest side, mm<input class="input" type="number" min="10" max="2000" bind:value={size} /></label>
          {/if}
          <label class="field">Shape
            <select class="input" bind:value={fill}>
              {#each fills as f (f.id)}<option value={f.id}>{f.label}: {f.note}</option>{/each}
            </select>
          </label>
          {#if fill === 'shell'}
            <label class="field">Wall, mm<input class="input" type="number" min="0.8" max="20" step="0.2" bind:value={wall} /></label>
          {/if}
          <label class="field">Printer bed, mm (optional)<input class="input mono" placeholder="220x220x250" bind:value={bed} /></label>
          <p class="note">The print is closed and rests flat; a model larger than the bed is cut into pieces that fit.</p>
        {/if}
      </fieldset>
      {#if placed}<p class="note">The files are in the model's own frame, not the survey's. OBJ, GLB and PLY come with placement.json, which says how to move them there.{#if covers} {covers}{/if}</p>{/if}
      <div class="acts">
        <button class="btn" type="button" onclick={() => (open = false)}>Close</button>
        <button class="btn primary" type="submit" disabled={busy || !formats.length || unready}>{busy ? 'Preparing…' : 'Export'}</button>
      </div>
      {#if busy && printing}<p class="note">Preparing a print takes about a minute.</p>{/if}
    </form>
  {:else if store.datasheet?.kind === 'full' && !store.fullMeshPath}
    <p class="note first">This full pass has no mesh to export: add a dense mesh to it first.</p>
  {:else}
    <p class="note first"><span class="of"><ProductIcon name="mesh" size={14} /></span>The model as OBJ, GLB or PLY, or prepared for a 3D printer as STL or 3MF.</p>
    <div class="acts"><button class="btn" onclick={() => (open = true)} disabled={!store.fullMeshPath}><Icon of={DownloadSimple} />Export the model</button></div>
  {/if}
  {#if report?.print}
    <p class="note">
      Print{#if report.print.scale_ratio} at 1:{report.print.scale_ratio}{/if}: {report.print.size_mm.map((v) => Math.round(v)).join(' × ')} mm, {report.print.pieces} {report.print.pieces === 1 ? 'piece' : 'pieces'}, {report.print.volume_cm3} cm³,
      {report.print.watertight ? 'closed' : 'not closed'}{#if report.print.wall_mm_actual}, wall {report.print.wall_mm_actual} mm{/if}{#if report.print.connected_parts && report.print.connected_parts > 1}, {report.print.connected_parts} separate parts{/if}.
      {#if report.print.thinner_than_wall}Some parts are thinner than the wall and may not print.{/if}
      {#if report.print.error}<span class="err">No print file was written: {report.print.error}</span>{/if}
    </p>
  {/if}
  {#if error}<p class="note err">{error}</p>{/if}
</Panel>

<style>
  .note.first { margin-bottom: var(--sp-3); }
  .of { display: inline-flex; margin-right: var(--sp-1); vertical-align: -2px; }
  .note { margin-top: var(--sp-2); overflow-wrap: anywhere; }
  .form { display: grid; gap: var(--sp-3); }
  fieldset { border: 1px solid var(--border); border-radius: var(--r-2); padding: var(--sp-3); display: grid; gap: var(--sp-2); min-width: 0; }
  legend { font-size: 12px; color: var(--text-dim); padding: 0 var(--sp-1); }
  .opt { display: flex; gap: var(--sp-2); align-items: baseline; font-size: 13px; flex-wrap: wrap; }
  .opt :global(.ic) { align-self: center; }
  .acts { display: flex; gap: var(--sp-2); flex-wrap: wrap; }
  .err { color: var(--error-ink); }
</style>
