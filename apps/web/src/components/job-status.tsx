'use client';

import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { request } from '@/lib/api';
import { badgeTokens } from '@/lib/colors';
import { jobRefetchInterval } from '@/lib/polling';

type JobRead = components['schemas']['JobRead'];

const statuses = {
  queued: { label: 'Queued', style: badgeTokens.neutral },
  running: { label: 'Running…', style: badgeTokens.info },
  succeeded: { label: 'Completed', style: badgeTokens.success },
  failed: { label: 'Failed', style: badgeTokens.error },
  cancelled: { label: 'Cancelled', style: badgeTokens.muted },
};

export function JobStatus({
  jobId,
  initialJob,
  onTerminal,
}: {
  jobId?: string | null;
  initialJob?: JobRead | null;
  onTerminal?: () => void;
}) {
  const query = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => request<JobRead>(`/jobs/${jobId}`),
    enabled: Boolean(jobId),
    initialData: initialJob ?? undefined,
    refetchInterval: jobRefetchInterval,
  });

  const job = query.data ?? initialJob;
  const status = job && statuses[job.status];
  const terminal = job?.status === 'succeeded' || job?.status === 'failed' || job?.status === 'cancelled';
  useEffect(() => {
    if (terminal) onTerminal?.();
  }, [job?.id, onTerminal, terminal]);
  return (
    <div className="action-row">
      {status && (
        <span role="status" className={`badge border ${status.style}`}>
          {status.label}{job.status === 'failed' && job.safe_error && ` · ${job.safe_error}`}
        </span>
      )}
      {!job && jobId && query.isPending && <span role="status" className="metadata">Loading job…</span>}
      {query.isError && (
        <>
          <p role="alert" className="feedback feedback-error">Job status could not be loaded.</p>
          <Button variant="outline" disabled={query.isFetching} onClick={() => query.refetch()}>Retry job status</Button>
        </>
      )}
    </div>
  );
}
