'use client';

import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Clock, Loader2, XCircle } from 'lucide-react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { request } from '@/lib/api';
import { jobRefetchInterval } from '@/lib/polling';

type JobRead = components['schemas']['JobRead'];

const statuses = {
  queued: { label: 'Queued', textClass: 'text-secondary', icon: Clock },
  running: { label: 'Running…', textClass: 'text-foreground', icon: Loader2 },
  succeeded: { label: 'Completed', textClass: 'text-foreground font-medium', icon: CheckCircle2 },
  failed: { label: 'Failed', textClass: 'text-danger font-medium', icon: AlertTriangle },
  cancelled: { label: 'Cancelled', textClass: 'text-secondary', icon: XCircle },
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

  const StatusIcon = status?.icon;

  return (
    <div className="action-row">
      {status && StatusIcon && (
        <span role="status" className={`inline-flex items-center gap-1.5 text-xs ${status.textClass}`}>
          <StatusIcon className="size-3.5 shrink-0" strokeWidth={1.65} aria-hidden="true" />
          <span>{status.label}{job.status === 'failed' && job.safe_error && ` · ${job.safe_error}`}</span>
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
