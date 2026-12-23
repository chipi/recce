// What the frame's top bar shows for the page underneath (RC-05 section 5): where the person is,
// the state chips, and the verbs the command palette offers.
import type { Snippet } from 'svelte';

export interface Crumb {
  label: string;
  href?: string;
  mono?: boolean;
}

export interface Command {
  id: string;
  label: string;
  hint?: string;
  run: () => void;
}

export const frame = $state<{ crumbs: Crumb[]; chips: Snippet | null; commands: Command[] }>({
  crumbs: [],
  chips: null,
  commands: []
});

const THEME_KEY = 'recce.studio.theme';
export type Theme = 'dark' | 'light';

function storedTheme(): Theme {
  try {
    return localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'dark';
  } catch {
    return 'dark';
  }
}

export const theme = $state<{ value: Theme }>({ value: storedTheme() });

export function setTheme(t: Theme) {
  theme.value = t;
  document.documentElement.dataset.theme = t;
  try {
    localStorage.setItem(THEME_KEY, t);
  } catch {
    /* storage unavailable: the choice lasts for this page */
  }
}

/** A token's value as the page renders it, for three.js, which cannot read CSS variables. */
export function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
