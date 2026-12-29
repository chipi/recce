<script lang="ts">
  // The one on/off control: a track with a knob, so that what can be switched looks it. Where a
  // state is only shown, say it in words instead.
  let { on, label, disabled = false, onflip }: { on: boolean; label: string; disabled?: boolean; onflip: () => void } = $props();
</script>

<button type="button" role="switch" aria-checked={on} aria-label={label} title={on ? `${label}: on` : `${label}: off`} {disabled} onclick={onflip}><span></span></button>

<style>
  /* `--switch` is the colour of on; the button is larger than the track, to be easy to hit. */
  button { display: inline-flex; align-items: center; padding: var(--sp-2) var(--sp-1); border: 0; background: transparent; cursor: pointer; flex: none; }
  span {
    position: relative; width: 30px; height: 18px; border-radius: var(--r-pill); border: 1px solid var(--text-faint);
    background: var(--bg-field); transition: background var(--dur-fast), border-color var(--dur-fast);
  }
  span::after {
    content: ''; position: absolute; top: 2px; left: 2px; width: 12px; height: 12px; border-radius: 50%;
    background: var(--text-dim); transition: transform var(--dur-fast) var(--ease), background var(--dur-fast);
  }
  button[aria-checked='true'] span { background: var(--switch, var(--accent)); border-color: var(--switch, var(--accent)); }
  button[aria-checked='true'] span::after { transform: translateX(12px); background: var(--bg-panel); }
  button:hover:not(:disabled) span { border-color: var(--text); }
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-2); }
  button:disabled { cursor: default; opacity: .5; }
  @media (prefers-reduced-motion: reduce) { span, span::after { transition: none; } }
</style>
