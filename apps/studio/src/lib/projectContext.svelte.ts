// What every page of one project shares: its id and name, its runs and history. The live page
// adds its own ProjectStore on top for the stream.
import { getContext, setContext } from 'svelte';
import { api, type ProjectDetail } from './api.ts';

const KEY = Symbol('project');

export class ProjectInfo {
  readonly id: string;
  detail = $state<ProjectDetail | null>(null);
  error = $state('');
  readonly name = $derived(this.detail?.name ?? '');

  constructor(id: string) {
    this.id = id;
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
export function projectTabs(id: string, path: string, library = false) {
  const base = `/projects/${id}`;
  return [
    { label: 'Live', href: base, icon: 'live' as const },
    { label: 'Report', href: `${base}/report`, icon: 'report' as const },
    { label: 'Jobs', href: `${base}/jobs`, icon: 'jobs' as const },
    { label: 'Shares', href: `${base}/shares`, icon: 'shares' as const },
    { label: 'Add photographs', href: `${base}/import`, icon: 'import' as const },
    ...(library ? [{ label: 'Library', href: `${base}/library`, icon: 'library' as const }] : []),
    { label: 'Develop', href: `${base}/develop`, icon: 'develop' as const }
  ].map((t) => ({ ...t, on: t.href === base ? path === base : path.startsWith(t.href) }));
}
