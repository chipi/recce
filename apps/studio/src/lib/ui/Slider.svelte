<script lang="ts">
  // A range that fills from its zero point toward the handle, stronger the further it is moved.
  import type { Component } from 'svelte';
  import Icon from '../Icon.svelte';
  import ArrowCounterClockwise from 'phosphor-svelte/lib/ArrowCounterClockwiseIcon';
  import { clamp, formatValue } from '../develop.ts';

  let {
    label,
    value,
    min,
    max,
    step = 0.05,
    zero = 0,
    color = 'var(--accent)',
    icon,
    swatch = false,
    onchange
  }: { label: string; value: number; min: number; max: number; step?: number; zero?: number; color?: string; icon?: Component; swatch?: boolean; onchange: (v: number) => void } = $props();

  const pos = (v: number) => ((clamp(v, min, max) - min) / (max - min)) * 100;
  const from = $derived(Math.min(pos(zero), pos(value)));
  const width = $derived(Math.abs(pos(value) - pos(zero)));
  const strength = $derived(Math.min(1, Math.abs(value - zero) / Math.max(Math.abs(min - zero), Math.abs(max - zero))));
</script>

<div class="slider">
  <label>
    <span class="name">{#if icon}<span class="glyph" style:color={color}><Icon of={icon} size={15} /></span>{/if}{#if swatch}<span class="swatch" style:background={color} aria-hidden="true"></span>{/if}{label}</span>
    <span class="rail">
      <span class="marks" aria-hidden="true">
        <span class="track"></span>
        <span class="fill" style:left="{from}%" style:width="{width}%" style:background={color} style:opacity={0.35 + 0.65 * strength}></span>
        <span class="tick" style:left="{pos(zero)}%"></span>
      </span>
      <input
        type="range"
        {min}
        {max}
        {step}
        {value}
        aria-valuetext={formatValue(value)}
        oninput={(e) => onchange(Number(e.currentTarget.value))}
        ondblclick={() => onchange(zero)}
      />
    </span>
    <output class="mono">{formatValue(value)}</output>
  </label>
  <button type="button" class="zero" onclick={() => onchange(zero)} disabled={value === zero} aria-label="Return {label} to zero" title="Return to zero">
    <Icon of={ArrowCounterClockwise} size={14} />
  </button>
</div>

<style>
  .name { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }
  .glyph { display: inline-flex; flex: none; }
  .swatch { width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .slider { display: grid; grid-template-columns: minmax(0, 1fr) 28px; gap: var(--sp-1); align-items: center; height: 36px; }
  label { display: grid; grid-template-columns: 96px minmax(0, 1fr) 44px; gap: var(--sp-2); align-items: center; font-size: var(--fs-sm); }
  .rail { position: relative; height: 36px; }
  /* Inset by half the handle, so the zero tick and the fill's end sit under its centre. */
  .marks { position: absolute; inset: 0 7px; }
  .track, .fill { position: absolute; top: 16px; height: 4px; border-radius: 2px; }
  .track { left: 0; right: 0; background: var(--border-strong); }
  .tick { position: absolute; top: 12px; width: 1px; height: 12px; background: var(--text-dim); }
  input { position: relative; width: 100%; height: 36px; margin: 0; appearance: none; background: transparent; cursor: pointer; }
  input::-webkit-slider-runnable-track { height: 36px; background: transparent; }
  input::-moz-range-track { height: 36px; background: transparent; }
  input::-webkit-slider-thumb { appearance: none; width: 14px; height: 14px; margin-top: 11px; border-radius: 50%; background: var(--text); border: 2px solid var(--bg-panel); }
  input::-moz-range-thumb { width: 10px; height: 10px; border-radius: 50%; background: var(--text); border: 2px solid var(--bg-panel); }
  output { text-align: right; color: var(--text-dim); }
  .zero { height: 36px; width: 28px; padding: 0; display: inline-flex; align-items: center; justify-content: center; border: 0; border-radius: var(--r-2); background: transparent; color: var(--text-dim); cursor: pointer; }
  .zero:hover:not(:disabled) { background: var(--bg-hover); color: var(--text); }
  .zero:disabled { opacity: .25; cursor: default; }
</style>
