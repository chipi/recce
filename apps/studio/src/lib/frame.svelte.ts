// What the frame's top bar shows for the page underneath (RC-05 section 5): where the person is,
// the state chips, the project's pages, and the verbs the command palette offers. All data:
// a page sets it and the layout draws it.
import { GAP_KINDS, RUN_TOKENS, gapToken } from './model.ts';
import type { SceneTheme } from './scene.ts';
import { parseOpen } from './develop.ts';

export interface Crumb {
  label: string;
  href?: string;
  mono?: boolean;
}

export interface Chip {
  label: string;
  value: string;
  tone?: 'ok' | 'warn' | 'err';
  title?: string;
  /** The value is a sentence, not a number or id: set in the interface face, not mono. */
  text?: boolean;
}

export type TabIcon = 'live' | 'report' | 'jobs' | 'shares' | 'import' | 'library' | 'develop';

export interface Tab {
  label: string;
  href: string;
  on: boolean;
  icon?: TabIcon;
}

export interface Command {
  id: string;
  label: string;
  hint?: string;
  run: () => void;
}

export const frame = $state<{ crumbs: Crumb[]; chips: Chip[]; tabs: Tab[]; commands: Command[] }>({
  crumbs: [],
  chips: [],
  tabs: [],
  commands: []
});

/** Clears what a page put in the bar; call it when the page goes. */
export function clearFrame() {
  frame.crumbs = [];
  frame.chips = [];
  frame.tabs = [];
  frame.commands = [];
}

const THEME_KEY = 'recce.studio.theme';
const MOTION_KEY = 'recce.studio.motion';
const SERVER_KEY = 'recce.studio.server';
const OPEN_KEY = 'recce.develop.open';
export type Theme = 'dark' | 'light';
export type Motion = 'system' | 'reduced';

function read(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function write(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage unavailable: the choice lasts for this page */
  }
}

export const prefs = $state<{ theme: Theme; motion: Motion; server: string; developOpen: string[] }>({
  theme: read(THEME_KEY) === 'light' ? 'light' : 'dark',
  motion: read(MOTION_KEY) === 'reduced' ? 'reduced' : 'system',
  // The Recce server the full pass and shares go to. Its token is never stored.
  server: read(SERVER_KEY) ?? '',
  developOpen: parseOpen(read(OPEN_KEY))
});

export function toggleSection(id: string) {
  prefs.developOpen = prefs.developOpen.includes(id) ? prefs.developOpen.filter((s) => s !== id) : [...prefs.developOpen, id];
  write(OPEN_KEY, JSON.stringify(prefs.developOpen));
}

export function setServer(address: string) {
  prefs.server = address.trim();
  write(SERVER_KEY, prefs.server);
}

export function setTheme(t: Theme) {
  prefs.theme = t;
  document.documentElement.dataset.theme = t;
  write(THEME_KEY, t);
}

export function setMotion(m: Motion) {
  prefs.motion = m;
  if (m === 'reduced') document.documentElement.dataset.motion = 'reduced';
  else delete document.documentElement.dataset.motion;
  write(MOTION_KEY, m);
}

/** A token's value as the page renders it. */
export function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** The scene's colours for the theme in force. */
export function sceneTheme(): SceneTheme {
  const gaps = Object.fromEntries(Object.keys(GAP_KINDS).map((k) => [k, cssVar(gapToken(k))]));
  const other = cssVar('--gap-other');
  return {
    accent: cssVar('--accent'),
    fresh: cssVar('--new'),
    gridMajor: cssVar('--grid-major'),
    gridMinor: cssVar('--grid-minor'),
    surface: cssVar('--surface-tint'),
    unconfirmed: cssVar('--unconfirmed'),
    pinStroke: cssVar('--pin-stroke'),
    pinText: cssVar('--pin-text'),
    runs: RUN_TOKENS.map(cssVar),
    gap: (kind) => gaps[kind] ?? other
  };
}
