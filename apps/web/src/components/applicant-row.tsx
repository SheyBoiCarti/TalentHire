'use client';

import Link from 'next/link';
import { useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { JobStatus } from '@/components/job-status';
import { MetricValue, ReviewFlags } from '@/components/evaluation-summary';
import { ApiError, request } from '@/lib/api';
import { jobRefetchInterval } from '@/lib/polling';
import { badgeTokens } from '@/lib/colors';

type ApplicationRead = components['schemas']['ApplicationRead'];
type JobRead = components['schemas']['JobRead'];
type EvaluateReceipt = components['schemas']['EvaluateReceipt'];

export interface ApplicantRowProps {
  application: ApplicationRead;
  isSelected: boolean;
  onToggleSelect: (id: string) => void;
  eligibility: { eligible: boolean; reason?: string };
  rowError?: string;
  receipt?: EvaluateReceipt;
  isEvaluating: boolean;
  onEvaluate: (id: string) => void;
  onViewEvaluation: (id: string, historical?: boolean) => void;
}

/**
 * Modular table row component for rendering an individual applicant in ApplicantTable.
 * Resolves ISSUE-025, ISSUE-042, and ISSUE-043.
 */
export function ApplicantRow({
  application: app,
  isSelected,
  onToggleSelect,
  eligibility,
  rowError,
  receipt,
  isEvaluating,
  onEvaluate,
  onViewEvaluation,
}: ApplicantRowProps) {
  const ev = app.current_evaluation ?? app.latest_historical_evaluation;

  const showReceipt = receipt && (
    receipt.status !== 'queued' || (!app.current_evaluation && receipt.job_id !== app.latest_job?.id)
  );

  const profileBadgeClass =
    app.profile_status === 'approved'
      ? badgeTokens.success
      : app.profile_status === 'draft'
      ? badgeTokens.draft
      : badgeTokens.error;

  const indexBadgeClass =
    app.index_status === 'ready'
      ? badgeTokens.success
      : app.index_status === 'pending' || app.index_status === 'running'
      ? badgeTokens.info
      : app.index_status === 'failed'
      ? badgeTokens.error
      : badgeTokens.muted;

  return (
    <tr className="hover:bg-[#f8faf7] transition-colors">
      <td className="p-3">
        <input
          type="checkbox"
          aria-label={`Select ${app.candidate_display_name}`}
          checked={isSelected}
          onChange={() => onToggleSelect(app.id)}
          className="rounded border-[#c2ccc1] text-[#245346] focus:ring-[#53816e]"
        />
      </td>
      <td className="p-3 font-medium text-[#183930]">
        <Link
          href={`/candidates/${app.candidate_id}?vacancy_id=${app.vacancy_id}`}
          className="underline underline-offset-2 hover:text-[#245346]"
        >
          {app.candidate_display_name}
        </Link>
      </td>
      <td className="p-3">
        <span className={`text-xs px-2 py-0.5 rounded font-medium border ${profileBadgeClass}`}>
          {app.profile_status}
        </span>
      </td>
      <td className="p-3">
        <span className={`text-xs px-2 py-0.5 rounded font-medium border ${indexBadgeClass}`}>
          {app.index_status === 'ready' ? 'Index ready' : app.index_status}
        </span>
        {app.index_status === 'ready' && app.indexed_evidence_count === 0 && (
          <span className="block text-[11px] text-[#68746a]">No scoreable evidence in this index</span>
        )}
        {app.index_status === 'unconfigured' && (
          <Link
            href="/settings"
            className="ml-1 text-[11px] text-[#245346] underline underline-offset-2"
          >
            Configure
          </Link>
        )}
        {app.index_status === 'failed' && <RetryIndex vacancyId={app.vacancy_id} />}
      </td>
      <td className="p-3">
        <JobStatus jobId={app.latest_job?.id} initialJob={app.latest_job} />
      </td>
      <td className="p-3 font-semibold text-[#183930]">
        <MetricValue value={ev?.metrics?.assessed_match} />
      </td>
      <td className="p-3 font-semibold text-[#183930]">
        <MetricValue value={ev?.metrics?.demonstrated_match} />
      </td>
      <td className="p-3">
        <MetricValue value={ev?.metrics?.coverage} />
      </td>
      <td className="p-3">
        <ReviewFlags metrics={ev?.metrics} />
      </td>
      <td className="p-3 text-xs">
        {app.review_summary?.shortlisted ? (
          <span className="font-medium text-[#245346]">Shortlisted</span>
        ) : app.review_summary?.shortlisted === false ? (
          <span className="text-[#8c988e]">Not shortlisted</span>
        ) : (
          <span className="text-[#8c988e]">—</span>
        )}
      </td>
      <td className="p-3 text-xs text-[#6e7f71]">
        {ev ? `${ev.as_of_date} UTC` : '—'}
        {ev && !ev.current && <span className="block">Historical</span>}
      </td>
      <td className="p-3 text-right">
        <div className="flex flex-col items-end gap-1">
          <div className="flex items-center gap-1">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onViewEvaluation(app.id)}
              aria-label={`View details for ${app.candidate_display_name}`}
            >
              Details
            </Button>
            {app.current_evaluation && app.latest_historical_evaluation && (
              <Button type="button" variant="outline" size="sm" onClick={() => onViewEvaluation(app.id, true)}>
                View latest historical evaluation
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onViewEvaluation(app.id)}
              aria-label="View evaluation"
            >
              View evaluation
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!eligibility.eligible || isEvaluating}
              title={eligibility.reason}
              onClick={() => onEvaluate(app.id)}
            >
              {isEvaluating ? 'Evaluating…' : 'Evaluate'}
            </Button>
          </div>
          {!eligibility.eligible && eligibility.reason && (
            <span className="text-[11px] text-[#8c988e] max-w-[140px] text-right">
              {eligibility.reason}
            </span>
          )}
          {rowError && (
            <span role="alert" className="text-[11px] text-[#9e4b3e]">
              {rowError}
            </span>
          )}
          {showReceipt && (
            <span
              aria-live="polite"
              className={`text-[11px] ${
                receipt.status === 'rejected' ? 'text-[#9e4b3e]' : 'text-[#245346]'
              }`}
            >
              {receipt.status === 'rejected'
                ? `Rejected: ${receipt.error}`
                : receipt.status === 'queued'
                ? 'Job queued'
                : 'Completed'}
            </span>
          )}
        </div>
      </td>
    </tr>
  );
}

function RetryIndex({ vacancyId }: { vacancyId: string }) {
  const queryClient = useQueryClient();
  const retry = useMutation({
    mutationFn: () => request<JobRead>('/settings/reindex/retry', { method: 'POST' }),
  });
  const jobId = retry.data?.id;
  const job = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => request<JobRead>(`/jobs/${jobId}`),
    initialData: retry.data,
    enabled: Boolean(jobId),
    refetchInterval: jobRefetchInterval,
  });
  const status = job.data?.status;
  useEffect(() => {
    if (!status) return;
    void queryClient.invalidateQueries({ queryKey: ['applications', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['reindex-status'] });
  }, [status, vacancyId, queryClient]);

  const busy = retry.isPending || status === 'queued' || status === 'running';
  return (
    <div className="mt-1 grid gap-1">
      <Button type="button" size="xs" variant="outline" disabled={busy} onClick={() => retry.mutate()}>
        {busy ? 'Retrying index…' : 'Retry indexing'}
      </Button>
      {retry.isError && <span role="alert">{retry.error instanceof ApiError ? retry.error.message : 'Index retry failed.'}</span>}
      {job.isError && <button type="button" className="underline" onClick={() => void job.refetch()}>Check retry status</button>}
      {(status === 'failed' || status === 'cancelled') && <span role="alert">Index retry {status}.</span>}
    </div>
  );
}
