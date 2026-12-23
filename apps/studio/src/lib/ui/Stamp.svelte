<script lang="ts">
  // One readiness stamp: the use, the verdict in words and colour, the requirement and the reason.
  import type { Stamp } from '../readiness.ts';
  import Icon from '../Icon.svelte';
  import CheckCircle from 'phosphor-svelte/lib/CheckCircleIcon';
  import XCircle from 'phosphor-svelte/lib/XCircleIcon';
  import Question from 'phosphor-svelte/lib/QuestionIcon';
  let { stamp }: { stamp: Stamp } = $props();
  const word = { pass: 'Ready', fail: 'Not ready', unknown: 'Not known' } as const;
  const icon = { pass: CheckCircle, fail: XCircle, unknown: Question } as const;
</script>

<article class={['stamp', stamp.verdict]}>
  <header>
    <span class="ic"><Icon of={icon[stamp.verdict]} on size={18} /></span>
    <b>{stamp.use}</b>
    <span class="verdict">{word[stamp.verdict]}</span>
  </header>
  <p class="because">{stamp.because}</p>
  <p class="note">Needs: {stamp.requirement}</p>
</article>

<style>
  .stamp { display: grid; gap: var(--sp-2); padding: var(--sp-3) var(--sp-4); border: 1px solid var(--border); border-left-width: 3px; border-radius: var(--r-2); background: var(--bg-raised); }
  .stamp.pass { border-left-color: var(--truth); }
  .stamp.fail { border-left-color: var(--error); }
  .stamp.unknown { border-left-color: var(--border-strong); }
  header { display: flex; align-items: center; gap: var(--sp-2); }
  .ic { display: inline-flex; }
  .pass .ic, .pass .verdict { color: var(--truth-ink); }
  .fail .ic, .fail .verdict { color: var(--error-ink); }
  .unknown .ic, .unknown .verdict { color: var(--text-dim); }
  .verdict { margin-left: auto; font-size: var(--fs-sm); font-weight: 500; }
  .because { line-height: 1.45; }
</style>
