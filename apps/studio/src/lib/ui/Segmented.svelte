<script lang="ts">
  // One choice out of a few (RC-IA, Controls): a bar of segments, exactly one of them on. Options
  // past the bar's room go in a menu at its end, so the control stays one line.
  type Option = { id: string; label: string; title?: string };
  let {
    options,
    more = [],
    moreLabel = 'More',
    value,
    label,
    onchange
  }: { options: Option[]; more?: Option[]; moreLabel?: string; value: string | null; label: string; onchange: (id: string) => void } = $props();
  const inMore = $derived(more.some((o) => o.id === value));
  function keys(e: KeyboardEvent, i: number) {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = options[(i + step + options.length) % options.length];
    onchange(next.id);
    (e.currentTarget as HTMLElement).parentElement?.querySelectorAll<HTMLElement>('[role=radio]')[(i + step + options.length) % options.length]?.focus();
  }
</script>

<div class="segmented" role="radiogroup" aria-label={label} style:--n={options.length}>
  {#each options as o, i (o.id)}
    <button type="button" role="radio" aria-checked={value === o.id} tabindex={value === o.id || (value === null && i === 0) || (inMore && i === 0) ? 0 : -1} title={o.title} onclick={() => onchange(o.id)} onkeydown={(e) => keys(e, i)}>{o.label}</button>
  {/each}
  {#if more.length}
    <select class={[inMore && 'on']} aria-label="{label}: {moreLabel}" value={inMore ? value : ''} onchange={(e) => e.currentTarget.value && onchange(e.currentTarget.value)}>
      <option value="" disabled>{moreLabel}</option>
      {#each more as o (o.id)}<option value={o.id}>{o.label}</option>{/each}
    </select>
  {/if}
</div>

<style>
  .segmented { display: flex; gap: 2px; padding: 2px; border: 1px solid var(--border); border-radius: var(--r-3); background: var(--bg-field); min-width: 0; }
  button, select { height: 32px; min-width: 0; border: 0; border-radius: var(--r-2); background: transparent; color: var(--text-dim); font: inherit; font-size: var(--fs-sm); font-weight: 500; cursor: pointer; }
  button { flex: 1 1 0; padding: 0 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  select { flex: 0 1 84px; padding: 0 4px; }
  button[aria-checked='true'], select.on { background: var(--bg-raised); color: var(--text); box-shadow: var(--seg-shadow); }
  button:focus-visible, select:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
</style>
