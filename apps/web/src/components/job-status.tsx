'use client';

import { useQuery } from '@tanstack/react-query';
import type { components } from '@api-types';
import { request } from '@/lib/api';
import { jobRefetchInterval } from '@/lib/polling';

type JobRead = components['schemas']['JobRead'];

export function JobStatus({
  jobId,
  initialJob,
}: {
  jobId?: string | null;
  initialJob?: JobRead | null;
}) {
  const query = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => request<JobRead>(`/jobs/${jobId}`),
    enabled: Boolean(jobId),
    initialData: initialJob ?? undefined,
    refetchInterval: jobRefetchInterval,
  });

  const job = query.data ?? initialJob;
  if (!job) {
    return <span className="text-xs text-[#8c988e]">—</span>;
  }

  let label = '';
  let badgeClass = 'text-xs px-2 py-0.5 rounded font-medium ';

  switch (job.status) {
    case 'queued':
      label = 'Queued';
      badgeClass += 'bg-[#f4f7f2] text-[#4f6b5c] border border-[#dce5d9]';
      break;
    case 'running':
      label = 'Running…';
      badgeClass += 'bg-[#eef4f0] text-[#2c5e43] border border-[#bcdbc7]';
      break;
    case 'succeeded':
      label = 'Completed';
      badgeClass += 'bg-[#e9f5ed] text-[#245346] border border-[#b2d9be]';
      break;
    case 'failed':
      label = job.safe_error ? `Failed: ${job.safe_error}` : 'Failed';
      badgeClass += 'bg-[#fdf4ee] text-[#9e4b3e] border border-[#e5c9b8]';
      break;
    case 'cancelled':
      label = 'Cancelled';
      badgeClass += 'bg-[#f7f7f7] text-[#737373] border border-[#e5e5e5]';
      break;
    default:
      label = job.status;
      badgeClass += 'bg-[#f4f7f2] text-[#4f6b5c]';
  }

  return (
    <div aria-live="polite" className="inline-flex items-center gap-1.5">
      <span className={badgeClass}>{label}</span>
    </div>
  );
}
