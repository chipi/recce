<script lang="ts">
  // One choice out of a few (RC-IA, Controls): a bar of segments, exactly one of them on. A label
  // is never cut off: segments that do not fit the bar's width move into the menu at its end.
  import { tick } from 'svelte';

  type Option = { id: string; label: string; title?: string; disabled?: boolean };
  let {
    options,
    more = [],
    moreLabel = 'More',
    value,
    label,
    onchange
  }: { options: Option[]; more?: Option[]; moreLabel?: string; value: string | null; label: string; onchange: (id: string) => void } = $props();

  let bar = $state<HTMLElement>();
  let fits = $state(Infinity);
  const shown = $derived(options.slice(0, fits));
  const menu = $derived([...options.slice(fits), ...more]);
  const inMenu = $derived(menu.some((o) => o.id === value));
  // The caller's name for its own extra options; plain "More" once overflowed segments join them.
  const menuName = $derived(fits < options.length ? 'More' : moreLabel);

  // Show every segment, then drop from the end while the bar overflows.
  async function measure() {
    if (!bar) return;
    fits = options.length;
    await tick();
    while (bar && fits > 1 && bar.scrollWidth > bar.clientWidth + 1) {
      fits -= 1;
      await tick();
    }
  }
  $effect(() => {
    void options.length;
    void more.length;
    if (!bar) return;
    void measure();
    let width = bar.clientWidth;
    const ro = new ResizeObserver(() => {
      if (!bar || Math.abs(bar.clientWidth - width) < 2) return;
      width = bar.clientWidth;
      void measure();
    });
    ro.observe(bar);
    return () => ro.disconnect();
  });

  function keys(e: KeyboardEvent, i: number) {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const at = (i + step + shown.length) % shown.length;
    if (shown[at].disabled) return;
    onchange(shown[at].id);
    bar?.querySelectorAll<HTMLElement>('[role=radio]')[at]?.focus();
  }
</script>

<div class="segmented" role="radiogroup" aria-label={label} bind:this={bar}>
  {#each shown as o, i (o.id)}
    <button type="button" role="radio" aria-checked={value === o.id} tabindex={value === o.id || ((value === null || inMenu) && i === 0) ? 0 : -1} title={o.title} disabled={o.disabled} onclick={() => onchange(o.id)} onkeydown={(e) => keys(e, i)}>{o.label}</button>
  {/each}
  {#if menu.length}
    <select class={[inMenu && 'on']} aria-label="{label}: {menuName}" value={inMenu ? value : ''} onchange={(e) => e.currentTarget.value && onchange(e.currentTarget.value)}>
      <option value="" disabled>{menuName}</option>
      {#each menu as o (o.id)}<option value={o.id}>{o.title ?? o.label}</option>{/each}
    </select>
  {/if}
</div>

<style>
  .segmented { display: flex; gap: 2px; padding: 2px; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-field); min-width: 0; overflow: hidden; }
  button, select { height: 32px; border: 0; border-radius: var(--r-2); background: transparent; color: var(--text-dim); font: inherit; font-size: var(--fs-sm); font-weight: 500; cursor: pointer; }
  /* A segment grows to share the bar and never shrinks below its label. */
  button { flex: 1 0 auto; padding: 0 8px; white-space: nowrap; }
  select { flex: 0 0 auto; max-width: 96px; padding: 0 4px; }
  button:disabled { opacity: .5; cursor: default; }
  button[aria-checked='true'], select.on { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
  button:focus-visible, select:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
</style>
