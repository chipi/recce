<script lang="ts">
  import { page } from '$app/state';
  import { namedPass } from '#lib/passes.ts';
  import ProjectShell from './ProjectShell.svelte';
  let { children } = $props();
</script>

<!-- SvelteKit reuses this component when only the id or the pass changes: each starts afresh. -->
{#key `${page.params.id} ${namedPass(page.url) ?? ''}`}
  <ProjectShell id={page.params.id as string} pass={namedPass(page.url)}>{@render children()}</ProjectShell>
{/key}
