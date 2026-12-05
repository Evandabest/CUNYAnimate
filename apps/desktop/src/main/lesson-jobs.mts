import { BrightspaceError } from '@cunyanimate/brightspace';
import { LocalIngestionError, type ActiveAccount, type createLocalIngestionClient } from './document-sync.mts';
import type { createSourceSession } from './source-session.mts';
import { workspaceFailure, type LessonJob, type LessonJobsAdapter } from '../shared/desktop.ts';

type LocalApi = ReturnType<typeof createLocalIngestionClient>;

const messages: Record<string, string> = {
  preview_refresh_required: 'The sources changed or expired. Review them again before generating a lesson.',
  preview_not_found: 'Review the sources again before generating a lesson.',
  job_not_found: 'This lesson job is no longer available to this account.',
  job_not_cancelable: 'The job already finished. Check its current status.',
  job_not_retryable: 'Wait for the job to finish before trying again.',
  job_interrupted: 'Lesson generation was interrupted. Review your sources before submitting a new job.',
  worker_unavailable: 'The local service has no generation worker configured.',
  session_expired: 'Sign in to Brightspace again to continue.',
  canceled: 'The Brightspace connection changed.',
};

function message(code: string) {
  return Object.hasOwn(messages, code) ? messages[code] : 'The local service could not complete the lesson request.';
}

export function lessonJobFailure(error: unknown) {
  const code = error instanceof LocalIngestionError || error instanceof BrightspaceError ? error.code : 'job_request_failed';
  return workspaceFailure(code, message(code));
}

function isState(value: unknown): value is LessonJob['state'] {
  return value === 'queued' || value === 'running' || value === 'completed' || value === 'failed' || value === 'canceled';
}

function isStage(value: unknown): value is LessonJob['stage'] {
  return value === null || value === 'planning' || value === 'synthesis' || value === 'rendering' || value === 'validation';
}

export function readLessonJob(value: unknown, expectedId?: string): LessonJob {
  const job = value as Record<string, unknown> | null;
  if (!job || job.contract_version !== '1.0.0' || typeof job.job_id !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(job.job_id)
      || (expectedId !== undefined && expectedId !== job.job_id) || !isState(job.state) || !isStage(job.stage)
      || typeof job.attempt !== 'number' || !Number.isSafeInteger(job.attempt) || job.attempt < 1) {
    throw new LocalIngestionError('invalid_job_response');
  }
  const serviceError = job.error as { code?: unknown } | undefined;
  const code = typeof serviceError?.code === 'string' && /^[a-z][a-z0-9_]{0,63}$/.test(serviceError.code)
    ? serviceError.code : 'worker_failed';
  const progress = typeof job.progress === 'number' && Number.isFinite(job.progress)
    ? Math.min(1, Math.max(0, job.progress)) : undefined;
  return { jobId: job.job_id, state: job.state, stage: job.stage, attempt: job.attempt,
    ...(progress !== undefined ? { progress } : {}),
    ...(job.state === 'failed' ? { error: { code, message: message(code) } } : {}) };
}

export function createLessonJobs(sources?: ReturnType<typeof createSourceSession>, service?: LocalApi): LessonJobsAdapter {
  async function scoped(work: (local: LocalApi, account: ActiveAccount, signal: AbortSignal) => Promise<unknown>, expectedId?: string) {
    if (!sources || !service) return workspaceFailure('generation_unavailable', 'The local job service is not available.');
    try {
      const result = await sources.runScoped((account, signal) => work(service, account, signal));
      return { ok: true as const, value: readLessonJob(result.value, expectedId) };
    } catch (error) {
      return lessonJobFailure(error);
    }
  }

  return {
    getLessonJob: (jobId) => scoped((local, account, signal) => local.getJob(account, jobId, signal), jobId),
    cancelLessonJob: (jobId) => scoped((local, account, signal) => local.cancelJob(account, jobId, signal), jobId),
    retryLessonJob: (jobId) => scoped((local, account, signal) => local.retryJob(account, jobId, signal)),
  };
}
