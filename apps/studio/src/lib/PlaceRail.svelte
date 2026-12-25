<script lang="ts">
  // The places of the Studio's computer: cards, disks, the home folder and named folders.
  import type { ImportPlace } from './api.ts';
  import { countText } from './browse.ts';
  import Icon from './Icon.svelte';
  import Folder from 'phosphor-svelte/lib/FolderIcon';
  import HardDrive from 'phosphor-svelte/lib/HardDriveIcon';
  import House from 'phosphor-svelte/lib/HouseIcon';
  import SimCard from 'phosphor-svelte/lib/SimCardIcon';

  let {
    places,
    here,
    asked,
    empty,
    onpick
  }: { places: ImportPlace[]; here: ImportPlace | undefined; asked: boolean; empty: string; onpick: (p: ImportPlace) => void } = $props();

  const icons = { card: SimCard, volume: HardDrive, home: House, folder: Folder };
</script>

<nav class="rail" aria-label="Places">
  {#each places as p (`${p.root}/${p.rel}`)}
    <button type="button" class={['place', here === p && 'on']} aria-current={here === p ? 'location' : undefined} onclick={() => onpick(p)}>
      <Icon of={icons[p.kind]} on={here === p} />
      <span class="words">
        <span>{p.label}</span>
        {#if p.state}<small class="faint">not answering</small>{/if}
        {#if p.camera}<small class="faint">{p.camera}</small>{/if}
        {#if p.photographs !== undefined}<small class="faint">{countText({ photographs: p.photographs, raw: p.raw ?? 0, videos: p.videos })}</small>{/if}
      </span>
    </button>
  {:else}
    <p class="note">{asked ? empty : 'Looking for cards and folders…'}</p>
  {/each}
</nav>

<style>
  .rail { display: grid; align-content: start; gap: 2px; padding: var(--sp-2); border-right: 1px solid var(--border); min-width: 0; }
  .place { display: flex; gap: var(--sp-2); align-items: flex-start; min-height: 36px; padding: var(--sp-2); border: 0; border-radius: var(--r-2); background: transparent; cursor: pointer; text-align: left; min-width: 0; }
  .place:hover { background: var(--bg-hover); }
  .place.on { background: var(--accent-soft); }
  .words { display: grid; min-width: 0; overflow-wrap: anywhere; }
  @media (max-width: 600px) { .rail { border-right: 0; border-bottom: 1px solid var(--border); } }
</style>
