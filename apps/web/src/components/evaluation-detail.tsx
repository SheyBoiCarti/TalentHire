'use client';

import { useEffect, useMemo } from 'react';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { MetricValue, ReviewFlags } from '@/components/evaluation-summary';
import { ExperienceBreakdown } from '@/components/experience-breakdown';
import { ReviewActions } from '@/components/review-actions';
import { ApiError, request } from '@/lib/api';

type ApplicationRead = components['schemas']['ApplicationRead'];
type ProfileRead = components['schemas']['ProfileRead'];
type ReviewedAttributeRead = components['schemas']['ReviewedAttributeRead'];
type EvidenceSpan = components['schemas']['EvidenceSpan'];
type CriterionResultRead = components['schemas']['CriterionResultRead'];
type DurationResult = components['schemas']['DurationResult'];

export interface EvaluationDetailProps {
  application: ApplicationRead;
  vacancyId: string;
  onClose?: () => void;
}

function getStatusLabel(state: string, points: number | null): { label: string; badgeClass: string } {
  switch (state) {
    case 'supported':
      return {
        label: `Supported (${points ?? 100} pts)`,
        badgeClass: 'bg-[#e9f5ed] text-[#245346] border-[#b2d9be]',
      };
    case 'partially_supported':
      return {
        label: `Partially Supported (${points ?? 50} pts)`,
        badgeClass: 'bg-[#eef4f0] text-[#2c5e43] border-[#bcdbc7]',
      };
    case 'contradicted':
      return {
        label: 'Contradicted (0 pts)',
        badgeClass: 'bg-[#fdf4ee] text-[#9e4b3e] border-[#e5c9b8]',
      };
    case 'needs_review':
      return {
        label: 'Needs Review (—)',
        badgeClass: 'bg-[#fff9e6] text-[#8a6d3b] border-[#e0cf87]',
      };
    case 'conflicting_evidence':
      return {
        label: 'Conflicting Evidence (—)',
        badgeClass: 'bg-[#fff2e8] text-[#a05e2d] border-[#e0b087]',
      };
    case 'not_demonstrated':
    default:
      return {
        label: 'Not Demonstrated (—)',
        badgeClass: 'bg-[#f4f6f3] text-[#6e7f71] border-[#dce2d9]',
      };
  }
}

function isDurationFacts(facts: unknown): facts is DurationResult {
  return typeof facts === 'object' && facts !== null && 'confirmed_months' in facts;
}

export function EvaluationDetail({ application, vacancyId, onClose }: EvaluationDetailProps) {
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose?.();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  const candidateId = application.candidate_id;
  const ev = application.current_evaluation;

  const profileQuery = useQuery({
    queryKey: ['profile', candidateId],
    queryFn: async () => {
      try {
        return await request<ProfileRead>(`/profiles/${candidateId}`);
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
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Evaluation details for ${application.candidate_display_name}`}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
    >
      <div className="relative flex max-h-[90vh] w-full max-w-4xl flex-col rounded-lg border border-[#e5ebe2] bg-white shadow-xl">
        {/* Header */}
        <header className="flex items-center justify-between border-b border-[#e5ebe2] p-4">
          <div>
            <h2 className="text-lg font-semibold text-[#183930]">
              {application.candidate_display_name} — Evaluation Details
            </h2>
            <p className="text-xs text-[#6e7f71]">
              Application ID: <span className="font-mono">{application.id}</span> · Status:{' '}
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
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onClose}
              aria-label="Close details"
            >
              Close (Esc)
            </Button>
          </div>
        </header>

        {/* Scrollable Content */}
        <div className="flex-1 overflow-y-auto p-6 grid gap-6">
          {/* Aggregate Metrics Header */}
          {ev ? (
            <div className="grid gap-3 rounded-lg border border-[#e5ebe2] bg-[#fafcf9] p-4">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="grid grid-cols-3 gap-6">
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
                          <span className="font-semibold text-[#245346]">
                            Source Excerpts & Locations ({evidenceIds.length}):
                          </span>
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
      </div>
    </div>
  );
}
