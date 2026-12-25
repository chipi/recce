<script lang="ts">
  // Linking a server, over the page.
  import type { LinkedServer } from './api.ts';
  import Dialog from './ui/Dialog.svelte';
  import LinkForm from './LinkForm.svelte';

  let { onclose, onlinked }: { onclose: () => void; onlinked: (s: LinkedServer) => void } = $props();
</script>

<Dialog title="Link a server" {onclose}>
  <LinkForm {onlinked} oncancel={onclose} />
</Dialog>
