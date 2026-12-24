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
export function projectTabs(id: string, path: string) {
  const base = `/projects/${id}`;
  return [
    { label: 'Live', href: base },
    { label: 'Report', href: `${base}/report` },
    { label: 'Jobs', href: `${base}/jobs` },
    { label: 'Shares', href: `${base}/shares` },
    { label: 'Import', href: `${base}/import` },
    { label: 'Develop', href: `${base}/develop` }
  ].map((t) => ({ ...t, on: t.href === base ? path === base : path.startsWith(t.href) }));
}
