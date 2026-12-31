// Trying a failed or stopped full pass again. The Studio's service keeps what the job asked for and
// sends it again, so the request from here has no body; the service says which jobs it can.
import type { Job } from './api.ts';

export function mayRetry(job: Job): boolean {
  return !!job.job_id && !!job.retry && (job.state === 'failed' || job.state === 'cancelled');
}

export function retryNote(job: Job): string {
  return job.retry?.from_scratch
    ? 'Starts a new pass with the same settings and photographs. This one was made from scratch, so every step is computed again.'
    : 'Starts a new pass with the same settings and photographs; steps already made are reused.';
}
