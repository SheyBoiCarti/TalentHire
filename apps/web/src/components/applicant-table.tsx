'use client';

import Link from 'next/link';
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { JobStatus } from '@/components/job-status';
import { MetricValue, ReviewFlags } from '@/components/evaluation-summary';
import { EvaluationDetail } from '@/components/evaluation-detail';
import { ComparisonView } from '@/components/comparison-view';
import { ApiError, request } from '@/lib/api';
import {
  isKeyEqual,
  rankCurrent,
  type CompatibilityKey,
} from '@/lib/evaluation';

type ApplicationRead = components['schemas']['ApplicationRead'];
type VacancyRead = components['schemas']['VacancyRead'];
type EvaluateReceipt = components['schemas']['EvaluateReceipt'];
type JobRead = components['schemas']['JobRead'];
type EvaluationRead = components['schemas']['EvaluationRead'];

interface ApplicantTableProps {
  vacancy: VacancyRead;
  applications: ApplicationRead[];
  activeEmbeddingGenerationId?: string | null;
}

export function ApplicantTable({
  vacancy,
  applications,
  activeEmbeddingGenerationId,
}: ApplicantTableProps) {
  const queryClient = useQueryClient();
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [detailAppId, setDetailAppId] = useState<string | null>(null);
  const [isComparing, setIsComparing] = useState(false);
  const [rowErrors, setRowErrors] = useState<Map<string, string>>(new Map());
  const [rowReceipts, setRowReceipts] = useState<Map<string, EvaluateReceipt>>(new Map());
  const [generalMessage, setGeneralMessage] = useState<string | null>(null);

  const fallbackGenerationId =
    activeEmbeddingGenerationId ??
    applications.find((a) => a.current_evaluation?.current)?.current_evaluation?.compatibility_key
      .embedding_generation_id;

  const activeKey: CompatibilityKey | null =
    vacancy.active_criteria && fallbackGenerationId
      ? {
          vacancy_id: vacancy.id,
          criteria_version_id: vacancy.active_criteria.id,
          embedding_generation_id: fallbackGenerationId,
          rule_version: 'rules_v1',
          scoring_version: 'scoring_v1',
        }
      : null;

  const evaluateSingle = useMutation({
    mutationFn: (applicationId: string) =>
      request<JobRead | EvaluationRead>(`/applications/${applicationId}/evaluate`, {
        method: 'POST',
      }),
    onSuccess: (_, applicationId) => {
      setRowErrors((prev) => {
        const next = new Map(prev);
        next.delete(applicationId);
        return next;
      });
      void queryClient.invalidateQueries({ queryKey: ['applications', vacancy.id] });
      void queryClient.invalidateQueries({ queryKey: ['vacancy', vacancy.id] });
    },
    onError: (failure, applicationId) => {
      const msg = failure instanceof ApiError ? failure.message : 'Evaluation request failed';
      setRowErrors((prev) => new Map(prev).set(applicationId, msg));
    },
  });

  const evaluateBatch = useMutation({
    mutationFn: (ids: string[]) =>
      request<EvaluateReceipt[]>(`/vacancies/${vacancy.id}/evaluate`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ application_ids: ids }),
      }),
    onSuccess: (receipts) => {
      const receiptMap = new Map<string, EvaluateReceipt>();
      for (const r of receipts) {
        receiptMap.set(r.application_id, r);
      }
      setRowReceipts(receiptMap);
      setSelectedIds(new Set());
      setGeneralMessage(`Batch evaluation requested for ${receipts.length} applicant(s).`);
      void queryClient.invalidateQueries({ queryKey: ['applications', vacancy.id] });
      void queryClient.invalidateQueries({ queryKey: ['vacancy', vacancy.id] });
    },
    onError: (failure) => {
      setGeneralMessage(failure instanceof ApiError ? failure.message : 'Batch evaluation failed');
    },
  });

  function getEligibility(app: ApplicationRead): { eligible: boolean; reason?: string } {
    if (vacancy.status !== 'open') {
      return { eligible: false, reason: 'Vacancy is closed' };
    }
    if (!vacancy.active_criteria) {
      return { eligible: false, reason: 'Criteria must be approved before evaluation' };
    }
    if (app.profile_status !== 'approved') {
      return { eligible: false, reason: 'Approve candidate profile before evaluating' };
    }
    if (app.index_status === 'unconfigured') {
      return { eligible: false, reason: 'Embedding provider not configured. Configure in AI settings.' };
    }
    if (app.index_status === 'pending' || app.index_status === 'running') {
      return { eligible: false, reason: 'Profile index is processing…' };
    }
    if (app.index_status === 'failed') {
      return { eligible: false, reason: 'Profile indexing failed. Check AI settings.' };
    }
    if (app.index_status !== 'ready') {
      return { eligible: false, reason: 'Profile index not ready. Wait for indexing or go to AI settings.' };
    }
    return { eligible: true };
  }

  // Group applications into sections
  const pending: ApplicationRead[] = applications.filter(
    (app) =>
      app.latest_job?.status === 'running' ||
      app.latest_job?.status === 'queued' ||
      app.index_status === 'pending' ||
      app.index_status === 'running'
  );
  const pendingIds = new Set(pending.map((a) => a.id));

  const failed: ApplicationRead[] = applications.filter(
    (app) =>
      (app.latest_job?.status === 'failed' || app.index_status === 'failed') &&
      !pendingIds.has(app.id)
  );
  const failedIds = new Set(failed.map((a) => a.id));

  const historicalStale: ApplicationRead[] = applications.filter(
    (app) =>
      app.current_evaluation &&
      !app.current_evaluation.current &&
      !pendingIds.has(app.id) &&
      !failedIds.has(app.id)
  );

  const incompatible: ApplicationRead[] = applications.filter(
    (app) =>
      app.current_evaluation &&
      app.current_evaluation.current &&
      (!activeKey || !isKeyEqual(app.current_evaluation.compatibility_key, activeKey)) &&
      !pendingIds.has(app.id) &&
      !failedIds.has(app.id)
  );

  const currentRanked: ApplicationRead[] = activeKey
    ? rankCurrent(
        applications.filter(
          (app) =>
            app.current_evaluation &&
            app.current_evaluation.current &&
            isKeyEqual(app.current_evaluation.compatibility_key, activeKey) &&
            !pendingIds.has(app.id) &&
            !failedIds.has(app.id)
        ),
        activeKey
      )
    : [];

  const unassessed: ApplicationRead[] = applications.filter(
    (app) =>
      !app.current_evaluation &&
      !pendingIds.has(app.id) &&
      !failedIds.has(app.id)
  );

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        if (next.size >= 100) return next;
        next.add(id);
      }
      return next;
    });
  };

  const toggleSelectAll = (sectionItems: ApplicationRead[]) => {
    const allSelected = sectionItems.length > 0 && sectionItems.every((app) => selectedIds.has(app.id));

    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        for (const app of sectionItems) next.delete(app.id);
      } else {
        for (const app of sectionItems) {
          if (next.size < 100) next.add(app.id);
        }
      }
      return next;
    });
  };

  function renderTable(sectionTitle: string, items: ApplicationRead[], ariaLabel: string) {
    if (items.length === 0) return null;

    const allSelected =
      items.length > 0 && items.every((app) => selectedIds.has(app.id));

    return (
      <div className="mb-6 grid gap-2">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-[#6e7f71]">
            {sectionTitle} ({items.length})
          </h3>
        </div>
        <div className="overflow-x-auto rounded-lg border border-[#e9ede5] bg-white">
          <table className="w-full text-left text-sm" aria-label={ariaLabel}>
            <thead className="border-b border-[#e9ede5] bg-[#fafcf9] text-xs text-[#6e7f71]">
              <tr>
                <th scope="col" className="p-3 w-10">
                  <input
                    type="checkbox"
                    aria-label={`Select all in ${sectionTitle}`}
                    checked={allSelected}
                    onChange={() => toggleSelectAll(items)}
                    disabled={items.length === 0}
                    className="rounded border-[#c2ccc1] text-[#245346] focus:ring-[#53816e]"
                  />
                </th>
                <th scope="col" className="p-3 font-semibold">Candidate</th>
                <th scope="col" className="p-3 font-semibold">Profile</th>
                <th scope="col" className="p-3 font-semibold">Index</th>
                <th scope="col" className="p-3 font-semibold">Job</th>
                <th scope="col" className="p-3 font-semibold">Assessed Match</th>
                <th scope="col" className="p-3 font-semibold">Demonstrated Match</th>
                <th scope="col" className="p-3 font-semibold">Coverage</th>
                <th scope="col" className="p-3 font-semibold">Review Flags</th>
                <th scope="col" className="p-3 font-semibold">Manual Shortlist</th>
                <th scope="col" className="p-3 font-semibold">Evaluation Date</th>
                <th scope="col" className="p-3 font-semibold text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#e9ede5]">
              {items.map((app) => {
                const eligibility = getEligibility(app);
                const isSelected = selectedIds.has(app.id);
                const rowError = rowErrors.get(app.id);
                const receipt = rowReceipts.get(app.id);
                const ev = app.current_evaluation;

                return (
                  <tr key={app.id} className="hover:bg-[#f8faf7] transition-colors">
                    <td className="p-3">
                      <input
                        type="checkbox"
                        aria-label={`Select ${app.candidate_display_name}`}
                        checked={isSelected}
                        onChange={() => toggleSelect(app.id)}
                        className="rounded border-[#c2ccc1] text-[#245346] focus:ring-[#53816e]"
                      />
                    </td>
                    <td className="p-3 font-medium text-[#183930]">
                      <Link
                        href={`/candidates/${app.candidate_id}`}
                        className="underline underline-offset-2 hover:text-[#245346]"
                      >
                        {app.candidate_display_name}
                      </Link>
                    </td>
                    <td className="p-3">
                      <span
                        className={`text-xs px-2 py-0.5 rounded font-medium ${
                          app.profile_status === 'approved'
                            ? 'bg-[#e9f5ed] text-[#245346] border border-[#b2d9be]'
                            : app.profile_status === 'draft'
                            ? 'bg-[#f4f7f2] text-[#4f6b5c] border border-[#dce5d9]'
                            : 'bg-[#fdf4ee] text-[#9e4b3e] border border-[#e5c9b8]'
                        }`}
                      >
                        {app.profile_status}
                      </span>
                    </td>
                    <td className="p-3">
                      <span
                        className={`text-xs px-2 py-0.5 rounded font-medium ${
                          app.index_status === 'ready'
                            ? 'bg-[#e9f5ed] text-[#245346] border border-[#b2d9be]'
                            : app.index_status === 'pending' || app.index_status === 'running'
                            ? 'bg-[#eef4f0] text-[#2c5e43] border border-[#bcdbc7]'
                            : app.index_status === 'failed'
                            ? 'bg-[#fdf4ee] text-[#9e4b3e] border border-[#e5c9b8]'
                            : 'bg-[#f7f7f7] text-[#737373] border border-[#e5e5e5]'
                        }`}
                      >
                        {app.index_status === 'ready' ? 'Index ready' : app.index_status}
                      </span>
                      {app.index_status === 'unconfigured' && (
                        <Link
                          href="/settings"
                          className="ml-1 text-[11px] text-[#245346] underline underline-offset-2"
                        >
                          Configure
                        </Link>
                      )}
                      {app.index_status === 'failed' && (
                        <Link
                          href="/settings/reindex"
                          className="ml-1 text-[11px] text-[#9e4b3e] underline underline-offset-2"
                        >
                          Retry
                        </Link>
                      )}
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
                    </td>
                    <td className="p-3 text-right">
                      <div className="flex flex-col items-end gap-1">
                        <div className="flex items-center gap-1">
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => setDetailAppId(app.id)}
                            aria-label={`View details for ${app.candidate_display_name}`}
                          >
                            Details
                          </Button>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => setDetailAppId(app.id)}
                            aria-label="View evaluation"
                          >
                            View evaluation
                          </Button>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={!eligibility.eligible || evaluateSingle.isPending}
                            title={eligibility.reason}
                            onClick={() => evaluateSingle.mutate(app.id)}
                          >
                            {evaluateSingle.isPending ? 'Evaluating…' : 'Evaluate'}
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
                        {receipt && (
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
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  const detailApp = detailAppId ? applications.find((a) => a.id === detailAppId) : null;
  const compareApps = Array.from(selectedIds)
    .map((id) => applications.find((a) => a.id === id))
    .filter((a): a is ApplicationRead => Boolean(a));

  return (
    <section className="grid gap-4" aria-label="Applicant workspace">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#e9ede5] pb-4">
        <div>
          <h2 className="text-xl font-semibold text-[#183930]">Applicant Workspace</h2>
          <p className="text-xs text-[#68746a]">
            {applications.length} total applicant(s) attached · {selectedIds.size} selected (max 100)
          </p>
        </div>
        <div className="flex items-center gap-3">
          {selectedIds.size === 2 && (
            <Button
              type="button"
              variant="outline"
              onClick={() => setIsComparing(true)}
            >
              Compare selected (2)
            </Button>
          )}
          <Button
            type="button"
            disabled={selectedIds.size === 0 || evaluateBatch.isPending}
            onClick={() => evaluateBatch.mutate(Array.from(selectedIds))}
          >
            {evaluateBatch.isPending
              ? 'Evaluating selected…'
              : `Evaluate selected (${selectedIds.size})`}
          </Button>
        </div>
      </div>

      {generalMessage && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-md border border-[#bcdbc7] bg-[#eef4f0] p-3 text-sm text-[#2c5e43]"
        >
          {generalMessage}
        </div>
      )}

      {applications.length === 0 ? (
        <p className="text-sm text-[#68746a] py-6">No candidates are attached to this vacancy yet.</p>
      ) : (
        <>
          {renderTable('Current Ranked', currentRanked, 'Current ranked applicants')}
          {renderTable('Pending', pending, 'Pending applicants and jobs')}
          {renderTable('Historical / Stale', historicalStale, 'Historical and stale applicants')}
          {renderTable('Incompatible', incompatible, 'Incompatible applicants')}
          {renderTable('Failed', failed, 'Failed applicants and jobs')}
          {renderTable('Unassessed', unassessed, 'Unassessed applicants')}
        </>
      )}

      {detailApp && (
        <EvaluationDetail
          application={detailApp}
          vacancyId={vacancy.id}
          onClose={() => setDetailAppId(null)}
        />
      )}

      {isComparing && compareApps.length === 2 && (
        <ComparisonView
          app1={compareApps[0]}
          app2={compareApps[1]}
          onClose={() => setIsComparing(false)}
        />
      )}
    </section>
  );
}
