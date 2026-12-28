// What every page of one project shares: its id and name, its runs and history. The live page
// adds its own ProjectStore on top for the stream.
import { getContext, setContext } from 'svelte';
import { api, type ProjectDetail } from './api.ts';
import { withPass, type PassRow } from './passes.ts';

const KEY = Symbol('project');

export class ProjectInfo {
  readonly id: string;
  /** The pass the page's address names, to be read and nothing else; null: the newest. */
  readonly pass: string | null;
  passes = $state.raw<PassRow[] | null>(null);
  passesError = $state('');
  detail = $state<ProjectDetail | null>(null);
  error = $state('');
  readonly name = $derived(this.detail?.name ?? '');

  constructor(id: string, pass: string | null = null) {
    this.id = id;
    this.pass = pass;
  }

  async reloadPasses(signal?: AbortSignal) {
    try {
      this.passes = await api.passes(this.id, signal);
      this.passesError = '';
    } catch (e) {
      if (!signal?.aborted) this.passesError = (e as Error).message;
    }
  }

  async reload(signal?: AbortSignal) {
    try {
      this.detail = await api.project(this.id, signal);
      this.error = '';
    } catch (e) {
      if (!signal?.aborted) this.error = (e as Error).message;
    }
  }
}

export function provideProject(info: ProjectInfo) {
  setContext(KEY, info);
}

export function projectInfo(): ProjectInfo {
  return getContext<ProjectInfo>(KEY);
}

/** The project's pages, in the order the top bar shows them. */
export function projectTabs(id: string, path: string, library = false, pass: string | null = null) {
  const base = `/projects/${id}`;
  return [
    { label: 'Live', href: base, icon: 'live' as const },
    { label: 'Report', href: `${base}/report`, icon: 'report' as const },
    { label: 'Jobs', href: `${base}/jobs`, icon: 'jobs' as const },
    { label: 'Shares', href: `${base}/shares`, icon: 'shares' as const },
    { label: 'Add photographs', href: `${base}/import`, icon: 'import' as const },
    ...(library ? [{ label: 'Library', href: `${base}/library`, icon: 'library' as const }] : []),
    { label: 'Develop', href: `${base}/develop`, icon: 'develop' as const }
  ].map((t) => ({
    ...t,
    on: t.href === base ? path === base : path.startsWith(t.href),
    // Live and Report show the pass that is open; the other tabs are not about one.
    href: t.icon === 'live' || t.icon === 'report' ? withPass(t.href, pass) : t.href
  }));
}
