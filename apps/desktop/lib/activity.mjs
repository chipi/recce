// What a quit would cut, as the service tells it (RFC-0023, "Running work at quit").
const PARTS = { originals: 'originals', results: 'results', caches: 'caches', catalog: 'the catalog folder' };

export async function findWork(get) {
  try {
    const { items } = await get('/activity');
    return [...new Set(items.map((item) => item.label))];
  } catch (err) {
    // A service that predates the route: what its other routes tell, which is less.
    if (err.status !== 404) throw err;
    return derivedWork(get);
  }
}

async function derivedWork(get) {
  const { catalogs } = await get('/catalogs');
  const work = catalogs
    .filter((c) => c.move?.running)
    .map((c) => `A move between disks: ${PARTS[c.move.kind] ?? c.move.kind} of the catalog ${c.name}`);
  const projects = (await get('/projects')).filter((p) => !p.damaged);
  const found = await Promise.all(
    projects.map(async (project) => {
      const at = `/projects/${encodeURIComponent(project.id)}`;
      const [detail, jobs] = await Promise.all([get(at), get(`${at}/jobs`)]);
      return projectWork(project.name, detail.runs, jobs);
    })
  );
  return [...work, ...found.flat()];
}

export function projectWork(name, runs, jobs) {
  const work = new Set();
  // A run without `import` is a phone's or a camera's capture, which its sender sends again.
  for (const run of runs) {
    if (run.ended_at || !run.import) continue;
    work.add(run.device === 'upload' ? `Taking in an upload into ${name}` : `An import into ${name}`);
  }
  if (jobs.some((j) => ['queued', 'running'].includes(j.state) && j.on_server === false)) {
    work.add(`Sending a full pass of ${name} to its server`);
  }
  return [...work];
}

export const STOP = 1;

// `work` null: the service did not say, which is not the same as nothing running.
export function quitQuestion(work, platform = process.platform) {
  if (work && !work.length) return null;
  return {
    type: 'question',
    message: work ? 'Work is running in Recce Studio.' : 'The Studio did not say whether work is running.',
    detail: work
      ? `${work.join('\n')}\n\nStopping cuts it. A move can be resumed and an upload that is being taken in goes on at the next start; a folder import ends as broken off, and what was still arriving is sent again. A full pass running on this computer goes on from its finished steps next time, and an unfinished download of a program goes on where it stopped.`
      : 'Stopping may cut an import, an upload or a move between disks.',
    buttons: [platform === 'darwin' ? 'Keep running in the menu bar' : 'Keep running', 'Stop and quit'],
    defaultId: 0,
    cancelId: 0
  };
}
