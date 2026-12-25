<script lang="ts">
  // Once, on a Mac with the browser on the Studio's computer, for a Studio set up before the
  // setup asked it: what macOS asks about.
  import { api } from './api.ts';
  import { auth } from './auth.svelte.ts';
  import Dialog from './library/Dialog.svelte';
  import PermissionsAsk from './PermissionsAsk.svelte';

  let open = $state(false);
  let answered = false;

  $effect(() => {
    if (!auth.token) return;
    // A Studio without the route, or a token that is refused, shows nothing.
    api.permissionsDue().then((d) => (open = open || d.ask), () => undefined);
  });

  function close() {
    open = false;
    if (!answered) void api.askPermissions(true).catch(() => undefined);
  }
</script>

{#if open}
  <Dialog title="Let the Studio read your photographs" onclose={close}>
    <PermissionsAsk later={close} done={close} answered={() => (answered = true)} />
  </Dialog>
{/if}
