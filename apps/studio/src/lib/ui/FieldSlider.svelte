<script lang="ts">
  // A slider over a coloured scale with its value in a field that can be typed into. The slider's
  // position and the value need not be the same number (a logarithmic scale).
  import type { Component } from 'svelte';
  import Icon from '../Icon.svelte';
  import { clamp } from '../develop.ts';

  let {
    label,
    icon,
    color,
    track,
    value,
    min,
    max,
    step,
    position,
    positions,
    valueAt,
    onchange
  }: {
    label: string;
    icon: Component;
    color: string;
    track: string;
    value: number | null;
    min: number;
    max: number;
    step: number;
    position: number;
    positions: { min: number; max: number };
    valueAt: (p: number) => number;
    onchange: (v: number) => void;
  } = $props();
  const id = $props.id();

  function typed(input: HTMLInputElement) {
    const v = input.valueAsNumber;
    if (Number.isNaN(v)) input.value = value === null ? '' : String(value);
    else {
      input.value = String(clamp(v, min, max));
      onchange(clamp(v, min, max));
    }
  }
</script>

<div class="row">
  <label for={id}><span style:color={color}><Icon of={icon} size={15} /></span>{label}</label>
  <input
    class="scale"
    type="range"
    min={positions.min}
    max={positions.max}
    value={position}
    style:--track={track}
    aria-label="{label} slider"
    aria-valuetext={value === null ? 'not known' : String(value)}
    oninput={(e) => onchange(valueAt(Number(e.currentTarget.value)))}
  />
  <input {id} class="input mono" type="number" {min} {max} {step} value={value ?? ''} placeholder="–" onchange={(e) => typed(e.currentTarget)} />
</div>

<style>
  .row { display: grid; grid-template-columns: 96px minmax(0, 1fr) 68px; gap: var(--sp-2); align-items: center; height: 36px; font-size: var(--fs-sm); }
  label { display: inline-flex; align-items: center; gap: 6px; }
  label span { display: inline-flex; }
  .input { height: 36px; width: 100%; padding: 0 var(--sp-1) 0 var(--sp-2); }
  .scale { width: 100%; height: 36px; margin: 0; appearance: none; background: transparent; cursor: pointer; }
  .scale::-webkit-slider-runnable-track { height: 6px; border-radius: 3px; background: var(--track); }
  .scale::-moz-range-track { height: 6px; border-radius: 3px; background: var(--track); }
  .scale::-webkit-slider-thumb { appearance: none; width: 14px; height: 14px; margin-top: -4px; border-radius: 50%; background: var(--text); border: 2px solid var(--bg-panel); }
  .scale::-moz-range-thumb { width: 10px; height: 10px; border-radius: 50%; background: var(--text); border: 2px solid var(--bg-panel); }
</style>
