<script lang="ts">
  import { page } from '$app/state';
  import ProjectShell from './ProjectShell.svelte';
  let { children } = $props();
</script>

<!-- SvelteKit reuses this component when only the id changes: a new project starts afresh. -->
{#key page.params.id}
  <ProjectShell id={page.params.id as string}>{@render children()}</ProjectShell>
{/key}
