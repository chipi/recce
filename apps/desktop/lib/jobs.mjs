const ACTIVE = new Set(['queued', 'running']);
const TOLD = new Set(['done', 'failed']);

// `state` holds only the passes that are not over; `silent` are projects that gave no answer.
export function reduceJobs(state = new Map(), jobs, silent = new Set()) {
  const next = new Map();
  const ended = [];
  for (const { projectId, projectName, job } of jobs) {
    const key = `${projectId}/${job.job_id}`;
    if (ACTIVE.has(job.state)) {
      next.set(key, { projectId, projectName, state: job.state, progress: job.progress ?? 0 });
    } else if (state.has(key) && TOLD.has(job.state)) {
      ended.push({ projectId, projectName, state: job.state });
    }
  }
  for (const [key, held] of state) {
    if (silent.has(held.projectId)) next.set(key, held);
  }
  return { state: next, ended };
}

const percent = (p) => `${Math.round(p * 100)}%`;

export function trayText(state) {
  const passes = [...state.values()];
  if (!passes.length) return { title: '', tooltip: 'Recce Studio' };
  const each = passes.map((p) => `${p.projectName} ${p.state === 'running' ? percent(p.progress) : 'waiting'}`);
  return {
    title: passes.length === 1 ? percent(passes[0].progress) : `${passes.length} passes`,
    tooltip: `Recce Studio: ${each.join(', ')}`
  };
}

// The Studio has no route for all running passes: each project is asked for its own.
export async function pollJobs(get) {
  const jobs = [];
  const silent = new Set();
  for (const project of await get('/projects')) {
    try {
      for (const job of await get(`/projects/${encodeURIComponent(project.id)}/jobs`)) {
        jobs.push({ projectId: project.id, projectName: project.name, job });
      }
    } catch {
      silent.add(project.id);
    }
  }
  return { jobs, silent };
}
