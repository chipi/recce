<script lang="ts">
  // The picked photograph and what the engine knows about it.
  import type { Camera } from '../api.ts';
  import { isConfirmed, uprightTurn } from '../model.ts';
  import { lazyThumb, type ThumbCache } from '../thumbs.ts';
  import Panel from '../ui/Panel.svelte';
  import Icon from '../Icon.svelte';
  import X from 'phosphor-svelte/lib/XIcon';

  let {
    cam,
    fullPass,
    missed = false,
    said = '',
    relaxed = false,
    pictureSide = null,
    thumbs,
    onclose
  }: { cam: Camera; fullPass?: boolean; missed?: boolean; said?: string; relaxed?: boolean; pictureSide?: number | null; thumbs: ThumbCache; onclose: () => void } = $props();
  const placedBy = $derived(cam.placed_by === 'device' ? 'the phone' : cam.placed_by === 'images' ? 'the images' : 'nothing yet');
</script>

<Panel title="Photograph">
  {#snippet actions()}<button class="iconbtn close" onclick={onclose} aria-label="Close the photograph"><Icon of={X} size={14} /></button>{/snippet}
  {#key `${cam.run_id}/${cam.photo_id}`}<div class="photo" {@attach lazyThumb(thumbs, cam.run_id, cam.photo_id, uprightTurn(cam))}></div>{/key}
  <dl class="kv">
    <dt>Photo</dt><dd>{cam.photo_id}</dd>
    <dt>Run</dt><dd>{cam.run_id}</dd>
    {#if !fullPass}
      <dt>Placed by</dt><dd>{placedBy}</dd>
      <dt>Confirmed</dt><dd>{isConfirmed(cam) ? 'yes' : 'no'}</dd>
    {/if}
    {#if typeof cam.agreement_m === 'number'}<dt>Off the phone's position</dt><dd>{(cam.agreement_m * 100).toFixed(1)} <span class="unit">cm</span></dd>{/if}
    {#if typeof cam.reprojection_px === 'number'}<dt>Reprojection error</dt><dd>{cam.reprojection_px.toFixed(1)} <span class="unit">px{#if pictureSide} in {fullPass ? '' : 'pictures up to '}{pictureSide} px{fullPass ? ' pictures' : ''}{/if}, median over its tracks</span></dd>{/if}
    {#if typeof cam.depth_m === 'number'}<dt>Distance to what it shows</dt><dd>{cam.depth_m.toFixed(2)} <span class="unit">m</span></dd>{/if}
  </dl>
  {#if missed}<p class="note missed">Not placed by the full pass</p>{/if}
  {#if missed && !fullPass && said}<p class="note">{said}</p>{/if}
  {#if relaxed && !fullPass}<p class="note">The full pass placed it with relaxed thresholds.</p>{/if}
  <p class="note">
    {#if fullPass}
      {#if missed}
        {said || 'It did not connect to the other photographs.'}
      {:else if relaxed}
        Placed with relaxed thresholds; its position is less certain.
      {:else}
        The full pass placed this photograph from the images.
      {/if}
    {:else if cam.placed_by === 'device'}
      {isConfirmed(cam)
        ? "Confirmed by the images: points triangulated at the phone's poses land on this photograph."
        : 'The phone placed this photograph; the images have not confirmed it. The held list says why.'}
    {:else}
      {isConfirmed(cam)
        ? 'Confirmed by the images: points triangulated from the photographs land on this one.'
        : 'The images have not confirmed this photograph. The held list says why.'}
    {/if}
  </p>
</Panel>

<style>
  .close { height: 22px; min-width: 22px; padding: 0; }
  .photo { width: 100%; aspect-ratio: 4/3; border-radius: var(--r-2); background: var(--bg-field) center/cover no-repeat; border: 1px solid var(--border); margin-bottom: var(--sp-3); }
  .note { margin-top: var(--sp-3); }
  .missed { color: var(--warn-ink); }
</style>
