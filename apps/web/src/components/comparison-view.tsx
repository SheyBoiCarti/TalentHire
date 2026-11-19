'use client';

import { useEffect, useMemo } from 'react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { MetricValue, ReviewFlags } from '@/components/evaluation-summary';
import { ExperienceBreakdown } from '@/components/experience-breakdown';
import { sameCompatibility } from '@/lib/evaluation';

type ApplicationRead = components['schemas']['ApplicationRead'];
type CriterionResultRead = components['schemas']['CriterionResultRead'];
type DurationResult = components['schemas']['DurationResult'];

export interface ComparisonViewProps {
  app1: ApplicationRead;
  app2: ApplicationRead;
  onClose: () => void;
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

export function ComparisonView({ app1, app2, onClose }: ComparisonViewProps) {
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  const ev1 = app1.current_evaluation;
  const ev2 = app2.current_evaluation;

  // Enforce sameCompatibility + server current guards on live DTOs
  const isCompatible = useMemo(() => {
    if (!ev1 || !ev2) return false;
    if (!ev1.current || !ev2.current) return false;
    return sameCompatibility(ev1, ev2);
  }, [ev1, ev2]);

  // Collect union of criterion keys
  const criterionKeys = useMemo(() => {
    if (!ev1?.results && !ev2?.results) return [];
    const keys = new Set<string>();
    if (ev1?.results) {
      for (const k of Object.keys(ev1.results)) keys.add(k);
    }
    if (ev2?.results) {
      for (const k of Object.keys(ev2.results)) keys.add(k);
    }
    return Array.from(keys);
  }, [ev1, ev2]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Applicant comparison"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
    >
      <div className="relative flex max-h-[90vh] w-full max-w-5xl flex-col rounded-lg border border-[#e5ebe2] bg-white shadow-xl">
        <header className="flex items-center justify-between border-b border-[#e5ebe2] p-4">
          <div>
            <h2 className="text-lg font-semibold text-[#183930]">Side-by-Side Applicant Comparison</h2>
            <p className="text-xs text-[#6e7f71]">
              Comparing <span className="font-medium text-[#183930]">{app1.candidate_display_name}</span> and{' '}
              <span className="font-medium text-[#183930]">{app2.candidate_display_name}</span>
            </p>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={onClose} aria-label="Close comparison">
            Close (Esc)
          </Button>
        </header>

        <div className="flex-1 overflow-y-auto p-6 grid gap-6">
          {!isCompatible ? (
            <div
              role="alert"
              className="rounded-lg border border-[#e5c9b8] bg-[#fdf4ee] p-4 text-xs text-[#9e4b3e]"
            >
              <h3 className="font-semibold text-sm mb-1">Comparison Refused: Incompatible or Stale Evaluations</h3>
              <p>
                Cannot compare applicants: both applicants must have current evaluation snapshots produced with
                identical criteria versions and embedding generations.
              </p>
              <ul className="mt-2 list-disc pl-5">
                <li>
                  {app1.candidate_display_name}:{' '}
                  {ev1 ? (ev1.current ? 'Current snapshot' : 'Stale / Historical snapshot') : 'Unassessed'}
                </li>
                <li>
                  {app2.candidate_display_name}:{' '}
                  {ev2 ? (ev2.current ? 'Current snapshot' : 'Stale / Historical snapshot') : 'Unassessed'}
                </li>
              </ul>
            </div>
          ) : (
            <>
              {/* Aggregate Comparison Cards */}
              <div className="grid grid-cols-2 gap-4">
                {/* Candidate 1 */}
                <div className="rounded-lg border border-[#e5ebe2] bg-[#fafcf9] p-4 grid gap-3">
                  <div className="flex items-center justify-between border-b border-[#e5ebe2] pb-2">
                    <h3 className="font-bold text-[#183930]">{app1.candidate_display_name}</h3>
                    <span className="text-xs text-[#6e7f71]">{ev1!.as_of_date} UTC</span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-center text-xs">
                    <div>
                      <span className="block text-[#6e7f71]">Assessed</span>
                      <MetricValue value={ev1!.metrics.assessed_match} className="font-bold text-[#183930]" />
                    </div>
                    <div>
                      <span className="block text-[#6e7f71]">Demonstrated</span>
                      <MetricValue value={ev1!.metrics.demonstrated_match} className="font-bold text-[#183930]" />
                    </div>
                    <div>
                      <span className="block text-[#6e7f71]">Coverage</span>
                      <MetricValue value={ev1!.metrics.coverage} className="font-bold text-[#183930]" />
                    </div>
                  </div>
                  <div className="flex justify-between items-center text-xs">
                    <ReviewFlags metrics={ev1!.metrics} />
                    <span className="text-[11px] text-[#6e7f71]">
                      Shortlist: {app1.review_summary?.shortlisted ? 'Yes' : app1.review_summary?.shortlisted === false ? 'No' : '—'}
                    </span>
                  </div>
                </div>

                {/* Candidate 2 */}
                <div className="rounded-lg border border-[#e5ebe2] bg-[#fafcf9] p-4 grid gap-3">
                  <div className="flex items-center justify-between border-b border-[#e5ebe2] pb-2">
                    <h3 className="font-bold text-[#183930]">{app2.candidate_display_name}</h3>
                    <span className="text-xs text-[#6e7f71]">{ev2!.as_of_date} UTC</span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-center text-xs">
                    <div>
                      <span className="block text-[#6e7f71]">Assessed</span>
                      <MetricValue value={ev2!.metrics.assessed_match} className="font-bold text-[#183930]" />
                    </div>
                    <div>
                      <span className="block text-[#6e7f71]">Demonstrated</span>
                      <MetricValue value={ev2!.metrics.demonstrated_match} className="font-bold text-[#183930]" />
                    </div>
                    <div>
                      <span className="block text-[#6e7f71]">Coverage</span>
                      <MetricValue value={ev2!.metrics.coverage} className="font-bold text-[#183930]" />
                    </div>
                  </div>
                  <div className="flex justify-between items-center text-xs">
                    <ReviewFlags metrics={ev2!.metrics} />
                    <span className="text-[11px] text-[#6e7f71]">
                      Shortlist: {app2.review_summary?.shortlisted ? 'Yes' : app2.review_summary?.shortlisted === false ? 'No' : '—'}
                    </span>
                  </div>
                </div>
              </div>

              {/* Criteria Detailed Comparison */}
              <section className="grid gap-4" aria-label="Criteria comparison">
                <h3 className="text-sm font-semibold uppercase tracking-wider text-[#183930]">
                  Criteria Breakdown Comparison ({criterionKeys.length})
                </h3>

                <div className="grid gap-4">
                  {criterionKeys.map((key) => {
                    const c1 = ev1!.results[key] as CriterionResultRead | undefined;
                    const c2 = ev2!.results[key] as CriterionResultRead | undefined;
                    const criterionName = c1?.name || c2?.name || key;
                    const strategy = c1?.evaluation_strategy || c2?.evaluation_strategy || 'unknown';
                    const weight = c1?.weight ?? c2?.weight ?? 0;

                    const status1 = c1 ? getStatusLabel(c1.state, c1.points) : null;
                    const status2 = c2 ? getStatusLabel(c2.state, c2.points) : null;

                    return (
                      <div
                        key={key}
                        className="rounded-lg border border-[#e5ebe2] bg-white p-4 text-xs grid gap-3"
                      >
                        <div className="border-b border-[#e5ebe2] pb-2">
                          <h4 className="text-sm font-bold text-[#183930]">{criterionName}</h4>
                          <span className="text-[11px] text-[#6e7f71]">
                            Strategy: {strategy} · Weight: {weight}
                          </span>
                        </div>

                        <div className="grid grid-cols-2 gap-4">
                          {/* Col 1 */}
                          <div className="grid gap-2 border-r border-[#e5ebe2] pr-4">
                            <span className="font-semibold text-[#183930]">{app1.candidate_display_name}:</span>
                            {c1 && status1 ? (
                              <>
                                <div>
                                  <span className={`rounded border px-2 py-0.5 text-xs font-semibold ${status1.badgeClass}`}>
                                    {status1.label}
                                  </span>
                                </div>
                                {c1.reasons && c1.reasons.length > 0 && (
                                  <p className="text-[#68746a]">
                                    <span className="font-semibold text-[#183930]">Reasons:</span> {c1.reasons.join(', ')}
                                  </p>
                                )}
                                {isDurationFacts(c1.facts) && (
                                  <div className="mt-1">
                                    <ExperienceBreakdown facts={c1.facts} />
                                  </div>
                                )}
                              </>
                            ) : (
                              <span className="text-[#8c988e] italic">No result recorded</span>
                            )}
                          </div>

                          {/* Col 2 */}
                          <div className="grid gap-2 pl-2">
                            <span className="font-semibold text-[#183930]">{app2.candidate_display_name}:</span>
                            {c2 && status2 ? (
                              <>
                                <div>
                                  <span className={`rounded border px-2 py-0.5 text-xs font-semibold ${status2.badgeClass}`}>
                                    {status2.label}
                                  </span>
                                </div>
                                {c2.reasons && c2.reasons.length > 0 && (
                                  <p className="text-[#68746a]">
                                    <span className="font-semibold text-[#183930]">Reasons:</span> {c2.reasons.join(', ')}
                                  </p>
                                )}
                                {isDurationFacts(c2.facts) && (
                                  <div className="mt-1">
                                    <ExperienceBreakdown facts={c2.facts} />
                                  </div>
                                )}
                              </>
                            ) : (
                              <span className="text-[#8c988e] italic">No result recorded</span>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
