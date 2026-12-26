<script lang="ts">
  // Beside the server and nodes: what a phone connects to.
  import Icon from './Icon.svelte';
  import DeviceMobile from 'phosphor-svelte/lib/DeviceMobileIcon';

  /** `link` false: in the setup, which covers the pages. */
  let { link = true }: { link?: boolean } = $props();
</script>

<p class="note">
  <Icon of={DeviceMobile} />
  <span>Phones talk to this Studio, not to the server or its nodes. The iPhone only trusts the Studio's own certificate
    on a home network or over Tailscale{#if link}: <a href="/pairing#addresses">which address the phone uses</a>.{:else}. The Pair a phone
    page says which address to use.{/if}</span>
</p>

<style>
  p { display: flex; align-items: start; gap: var(--sp-2); margin: 0; color: var(--text-dim); font-size: var(--fs-sm); }
  span { min-width: 0; }
</style>
