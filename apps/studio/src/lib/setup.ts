// What the setup after the first start decides, apart from its markup.
import type { SetupStep, SetupStepId, SetupView } from './api.ts';

export const TITLES: Record<SetupStepId, string> = {
  catalog: 'Catalog',
  permissions: 'Permissions',
  rendering: 'Rendering',
  nodes: 'Render nodes',
  phone: 'Phone'
};

export type At = SetupStepId | 'summary';

/** The steps this Studio goes through: the permissions only where the system asks them, the nodes
    only once a server is linked (a member is told whose they are). `here`: this computer makes the
    models itself, and no server or node is set up. */
export function shownSteps(view: SetupView, here = false): SetupStep[] {
  return view.steps.filter((s) => {
    if (here && (s.id === 'rendering' || s.id === 'nodes')) return false;
    return s.id === 'permissions' ? s.state !== 'not_applicable' : s.id !== 'nodes' || view.role !== null;
  });
}

/** A first start takes up where it was left; a second run starts at the beginning. */
export function startAt(view: SetupView, again: boolean, here = false): At {
  const shown = shownSteps(view, here);
  return (again ? shown[0] : shown.find((s) => s.state === 'todo'))?.id ?? 'summary';
}

const ORDER: SetupStepId[] = ['catalog', 'permissions', 'rendering', 'nodes', 'phone'];

export function after(view: SetupView, at: SetupStepId, here = false): At {
  return shownSteps(view, here).find((s) => ORDER.indexOf(s.id) > ORDER.indexOf(at))?.id ?? 'summary';
}

export function before(view: SetupView, at: At, here = false): SetupStepId | null {
  const limit = at === 'summary' ? ORDER.length : ORDER.indexOf(at);
  return shownSteps(view, here).findLast((s) => ORDER.indexOf(s.id) < limit)?.id ?? null;
}

export const stateWord = (s: SetupStep) => ({ done: 'Done', skipped: 'Skipped', todo: 'Not yet', not_applicable: "The owner's" })[s.state];

const WHERE: Record<SetupStepId, { href: string | null; label: string }> = {
  catalog: { href: '/settings#catalogs', label: 'Settings, Catalogs' },
  permissions: { href: null, label: 'System Settings, Privacy & Security' },
  rendering: { href: '/settings#server', label: 'Settings, Recce servers' },
  nodes: { href: '/nodes', label: 'Render nodes' },
  phone: { href: '/pairing', label: 'Pair a phone' }
};

export function summaryLines(view: SetupView, here = false) {
  return shownSteps(view, here).map((s) => ({
    id: s.id,
    title: TITLES[s.id],
    state: s.state,
    word: stateWord(s),
    detail: s.id === 'catalog' && s.detail ? `Your catalog is at ${s.detail}` : s.detail,
    where: WHERE[s.id]
  }));
}

/** An address only its own machine reaches. */
export const onlyHere = (url: string) => /\/\/(127\.|localhost|\[::1\])/.test(url);
