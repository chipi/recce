<script lang="ts">
  // Six small drawings, one a tool.
  import type { ToolId } from '../bench.ts';
  let { tool }: { tool: ToolId } = $props();
</script>

<svg viewBox="0 0 32 28" aria-hidden="true">
  {#if tool === 'long'}
    <path d="M5 21 27 7M3 17l5 8M24 3l5 8" />
  {:else if tool === 'high'}
    <path d="M16 4v18M11 4h10M12 9l4-5 4 5" /><ellipse cx="16" cy="23" rx="11" ry="3" class="soft" />
  {:else if tool === 'steep'}
    <path d="M4 23h24L28 7Z" class="soft" /><path d="M4 23h24M4 23 28 7M13 23a9 9 0 0 0-1.5-5" />
  {:else if tool === 'surface'}
    <path d="M3 18 11 6l17 3-4 14-16 1Z" class="soft" /><path d="M3 18 11 6l17 3-4 14-16 1Z" />
  {:else if tool === 'heap'}
    <path d="M7 18c4-2 5-11 9-11s5 9 9 11Z" class="soft" /><path d="M2 18h5c4-2 5-11 9-11s5 9 9 11h5M7 18h18" />
  {:else}
    <path d="M3 10h6l5 12h5l4-9h6" /><path d="M16 2v24" class="cut" />
  {/if}
</svg>

<style>
  svg { width: 32px; height: 28px; flex: none; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
  .soft { fill: currentColor; fill-opacity: .28; stroke: none; }
  ellipse.soft { fill-opacity: .4; }
  .cut { stroke-dasharray: 3 4; stroke-width: 1.8; }
</style>
