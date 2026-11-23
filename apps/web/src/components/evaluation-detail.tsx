'use client';

import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { MetricValue, ReviewFlags } from '@/components/evaluation-summary';
import { ExperienceBreakdown } from '@/components/experience-breakdown';
import { ReviewActions } from '@/components/review-actions';
import { ApiError, request } from '@/lib/api';
import { getStatusLabel, isDurationFacts } from '@/lib/evaluation';
import { Dialog } from '@base-ui/react/dialog';
import { WorkspaceDialog } from '@/components/workspace-dialog';

type ApplicationRead = components['schemas']['ApplicationRead'];
type ProfileRead = components['schemas']['ProfileRead'];
type ReviewedAttributeRead = components['schemas']['ReviewedAttributeRead'];
type EvidenceSpan = components['schemas']['EvidenceSpan'];
type CriterionResultRead = components['schemas']['CriterionResultRead'];

export interface EvaluationDetailProps {
  application: ApplicationRead;
  vacancyId: string;
  historical?: boolean;
  onClose?: () => void;
}

export function EvaluationDetail({ application, vacancyId, historical, onClose }: EvaluationDetailProps) {
  const ev = historical
    ? application.latest_historical_evaluation
    : application.current_evaluation ?? application.latest_historical_evaluation;
  const profileId = ev?.profile_version_id ?? application.profile_id ?? application.candidate_id;

  const profileQuery = useQuery({
    queryKey: ['profile', profileId],
    queryFn: async () => {
      try {
        return await request<ProfileRead>(`/profiles/${profileId}`);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          return null;
        }
        throw err;
      }
    },
  });

  const profile = profileQuery.data ?? null;

  // Index profile attributes by ID for resolving evidence excerpts
  const attributeMap = useMemo(() => {
    const map = new Map<string, ReviewedAttributeRead>();
    if (profile?.attributes) {
      for (const attr of profile.attributes) {
        map.set(attr.id, attr);
      }
    }
    return map;
  }, [profile]);

  const criteriaResults: CriterionResultRead[] = useMemo(() => {
    if (!ev?.results) return [];
    return Object.values(ev.results) as CriterionResultRead[];
  }, [ev]);

  return (
    <WorkspaceDialog label={`Evaluation details for ${application.candidate_display_name}`} onClose={onClose}>
        {/* Header */}
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e5ebe2] p-4">
          <div>
            <h2 className="text-lg font-semibold text-[#183930]">
              {application.candidate_display_name} — Evaluation Details
            </h2>
            <p className="text-xs text-[#6e7f71]">
              Application ID: <span className="font-mono [overflow-wrap:anywhere]">{application.id}</span> · Status:{' '}
              <span className="font-medium text-[#245346]">{application.profile_status}</span>
            </p>
          </div>
          <div className="flex items-center gap-2">
            {profile?.document_id && (
              <a
                href={`/api/v1/documents/${profile.document_id}/content`}
                download
                className="inline-flex items-center rounded border border-[#c2ccc1] px-2.5 py-1 text-xs font-medium text-[#245346] hover:bg-[#fafcf9]"
                title="Download verified source document"
              >
                Original Document
              </a>
            )}
            <Dialog.Close
              render={<Button type="button" variant="outline" size="sm" aria-label="Close details" />}
            >
              Close (Esc)
            </Dialog.Close>
          </div>
        </header>

        {/* Scrollable Content */}
        <div className="grid flex-1 gap-6 overflow-y-auto p-4 sm:p-6">
          {/* Aggregate Metrics Header */}
          {ev ? (
            <div className="grid gap-3 rounded-lg border border-[#e5ebe2] bg-[#fafcf9] p-4">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="grid w-full grid-cols-2 gap-3 sm:w-auto sm:grid-cols-3 sm:gap-6">
                  <div>
                    <span className="block text-xs font-semibold text-[#6e7f71]">Assessed Match</span>
                    <MetricValue
                      value={ev.metrics.assessed_match}
                      className="text-lg font-bold text-[#183930]"
                    />
                  </div>
                  <div>
                    <span className="block text-xs font-semibold text-[#6e7f71]">Demonstrated Match</span>
                    <MetricValue
                      value={ev.metrics.demonstrated_match}
                      className="text-lg font-bold text-[#183930]"
                    />
                  </div>
                  <div>
                    <span className="block text-xs font-semibold text-[#6e7f71]">Evidence Coverage</span>
                    <MetricValue
                      value={ev.metrics.coverage}
                      className="text-lg font-bold text-[#183930]"
                    />
                  </div>
                </div>

                <div className="text-right">
                  <span className="block text-xs text-[#6e7f71]">Pinned UTC Date</span>
                  <span className="text-xs font-semibold text-[#183930]">{ev.as_of_date} UTC</span>
                  <div className="mt-1">
                    <ReviewFlags metrics={ev.metrics} />
                  </div>
                </div>
              </div>

              {/* General Derived Summary */}
              <div className="border-t border-[#e5ebe2] pt-2 text-xs text-[#68746a]">
                <span className="font-semibold text-[#183930]">General summary (Derived, outside aggregate metrics):</span>{' '}
                Evaluated against approved criteria using deterministic rules on {ev.as_of_date} UTC.{' '}
                {ev.current ? 'Current snapshot matches active inputs.' : 'Evaluation is historical/stale.'}
              </div>
            </div>
          ) : (
            <div className="rounded border border-[#e5ebe2] bg-[#fafcf9] p-4 text-xs text-[#6e7f71]">
              No evaluation snapshot recorded for this applicant yet.
            </div>
          )}

          {/* Criteria Evidence Details */}
          {criteriaResults.length > 0 && (
            <section className="grid gap-4" aria-label="Criterion evaluation results">
              <h3 className="text-sm font-semibold uppercase tracking-wider text-[#183930]">
                Criteria & Backed Evidence ({criteriaResults.length})
              </h3>

              <div className="grid gap-3">
                {criteriaResults.map((c) => {
                  const status = getStatusLabel(c.state, c.points);
                  const reasons = c.reasons ?? [];
                  const evidenceIds = c.evidence_ids ?? [];
                  const requiredTerms: string[] = Array.isArray(c.facts?.required_evidence_terms)
                    ? c.facts.required_evidence_terms : [];
                  const matchedTerms = Array.isArray(c.facts?.matched_evidence_terms)
                    ? c.facts.matched_evidence_terms : [];

                  return (
                    <article
                      key={c.criterion_id}
                      className="grid gap-2 rounded-lg border border-[#e5ebe2] bg-white p-4 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e5ebe2] pb-2">
                        <div>
                          <h4 className="text-sm font-bold text-[#183930]">{c.name}</h4>
                          <span className="text-[11px] text-[#6e7f71]">
                            Strategy: {c.evaluation_strategy} · Priority: {c.priority} · Weight: {c.weight}
                          </span>
                        </div>
                        <div>
                          <span
                            className={`rounded border px-2 py-0.5 text-xs font-semibold ${status.badgeClass}`}
                          >
                            {status.label}
                          </span>
                        </div>
                      </div>

                      {/* Rule reasons */}
                      {reasons.length > 0 && (
                        <div>
                          <span className="font-semibold text-[#6e7f71]">Reasons:</span>{' '}
                          <span className="text-[#183930]">{reasons.join(', ')}</span>
                        </div>
                      )}

                      {requiredTerms.length > 0 && (
                        <ul className="grid gap-1" aria-label="Required evidence phrases">
                          {requiredTerms.map((term) => (
                            <li key={term}>
                              <strong>{matchedTerms.includes(term) ? 'Matched' : 'Unverified'}</strong>{' '}
                              {term}
                            </li>
                          ))}
                        </ul>
                      )}

                      {/* Duration Breakdown Facts */}
                      {isDurationFacts(c.facts) && (
                        <div className="mt-1">
                          <span className="block font-semibold text-[#6e7f71] mb-1">
                            Experience Facts & Intervals:
                          </span>
                          <ExperienceBreakdown facts={c.facts} />
                        </div>
                      )}

                      {/* Evidence Spans / Source Excerpts */}
                      {evidenceIds.length > 0 && (
                        <div className="mt-2 grid gap-1.5 border-t border-[#e5ebe2] pt-2">
                          {reasons.includes('semantic_only') ? (
                            <p className="text-[#68746a]">
                              Similarity search excerpts for manual review. They may be unrelated to this criterion and earned no points.
                            </p>
                          ) : (
                            <span className="font-semibold text-[#245346]">
                              Source Excerpts &amp; Locations ({evidenceIds.length})
                            </span>
                          )}
                          <div className="grid gap-2">
                            {evidenceIds.map((attrId) => {
                              const attr = attributeMap.get(attrId);
                              const spans: EvidenceSpan[] = attr?.evidence ?? [];

                              return (
                                <div
                                  key={attrId}
                                  className="rounded border border-[#eef2ec] bg-[#fbfdfa] p-2 text-xs"
                                >
                                  <div className="text-[11px] font-mono text-[#6e7f71]">
                                    Attribute: {attrId} {attr ? `(${attr.kind})` : ''}
                                  </div>
                                  {spans.length > 0 ? (
                                    <div className="mt-1 grid gap-1">
                                      {spans.map((s: EvidenceSpan, idx: number) => (
                                        <div key={idx} className="grid gap-0.5">
                                          <div className="text-[11px] text-[#2c5e43]">
                                            Location: <span className="font-mono">{s.block_id}:{s.start}-{s.end}</span>
                                          </div>
                                          <blockquote className="border-l-2 border-[#53816e] pl-2 text-xs text-[#183930]">
                                            {s.excerpt}
                                          </blockquote>
                                        </div>
                                      ))}
                                    </div>
                                  ) : (
                                    <p className="text-[11px] text-[#8c988e] italic">
                                      Referenced attribute has no parsed evidence spans.
                                    </p>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            </section>
          )}

          {/* Manual Review Actions & History */}
          <ReviewActions
            applicationId={application.id}
            vacancyId={vacancyId}
            currentShortlist={application.review_summary?.shortlisted}
          />
        </div>
    </WorkspaceDialog>
  );
}
