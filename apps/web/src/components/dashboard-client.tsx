'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMemo } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  ChevronRight,
  Clock,
  FileWarning,
  ListChecks,
  Plus,
  RefreshCw,
} from 'lucide-react';
import type { components } from '@api-types';
import { Button, buttonVariants } from '@/components/ui/button';
import { WorkspacePage } from '@/components/workspace-page';
import { ApiError, request, requestAll } from '@/lib/api';
import { loadDashboardRanking, projectDashboard } from '@/lib/dashboard';
import { vacancyHref } from '@/lib/vacancy-location';

type SettingsRead = components['schemas']['SettingsRead'];
type VacancyRead = components['schemas']['VacancyRead'];
type DemoRead = components['schemas']['DemoRead'];
type WorkerHealthRead = components['schemas']['WorkerHealthRead'];

export interface DashboardClientProps {
  isDemo?: boolean;
}

export default function DashboardClient({ isDemo = false }: DashboardClientProps) {
  const router = useRouter();
  const queryClient = useQueryClient();

  const settings = useQuery({ queryKey: ['settings'], queryFn: () => request<SettingsRead>('/settings') });
  const vacancies = useQuery({
    queryKey: ['vacancies'],
    queryFn: ({ signal }) => requestAll<VacancyRead>('/vacancies', signal),
    staleTime: 0,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
  });

  const openVacancyIds = useMemo(
    () => (vacancies.data ?? []).filter((vacancy) => vacancy.status === 'open').map((vacancy) => vacancy.id),
    [vacancies.data],
  );

  const rankingQuery = useQuery({
    queryKey: ['dashboard-ranking', openVacancyIds],
    queryFn: ({ signal }) => loadDashboardRanking(openVacancyIds, signal),
    enabled: vacancies.isSuccess,
    staleTime: 0,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    placeholderData: keepPreviousData,
  });

  const showDemo = settings.data?.llm.supported_providers.includes('mock') ?? isDemo;
  const demo = useMutation({
    mutationFn: () => request<DemoRead>('/demo/software-engineer', { method: 'POST' }),
    onSuccess: (fixture) => {
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      void queryClient.invalidateQueries({ queryKey: ['settings'] });
      router.push(`/vacancies/${fixture.vacancy_id}`);
    },
  });

  function handleRefresh() {
    void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
    void queryClient.invalidateQueries({ queryKey: ['dashboard-ranking'] });
  }

  const hasVacancies = vacancies.data !== undefined;
  const isRankingInitialLoad = hasVacancies && openVacancyIds.length > 0 && rankingQuery.isPending && !rankingQuery.data;
  const isRankingPlaceholder = hasVacancies && openVacancyIds.length > 0 && rankingQuery.isPlaceholderData;
  const projection = useMemo(() => {
    if (!vacancies.data) return null;
    return projectDashboard(vacancies.data, rankingQuery.data ?? []);
  }, [vacancies.data, rankingQuery.data]);
  const workerHealth = useQuery({
    queryKey: ['worker-health'],
    queryFn: ({ signal }) => request<WorkerHealthRead>('/health/worker', { signal }),
    enabled: Boolean(projection && (projection.processing ?? 0) > 0),
    refetchInterval: projection && (projection.processing ?? 0) > 0 ? 5000 : false,
  });

  function renderMetricValue(value: number | null | undefined, loading: boolean) {
    if (loading) {
      return <span className="text-[28px] leading-[34px] font-semibold text-secondary tabular-nums">…</span>;
    }
    if (value === null || value === undefined) {
      return <span className="text-[20px] leading-[34px] font-semibold text-secondary">Unavailable</span>;
    }
    return <span className="text-[28px] leading-[34px] font-semibold text-foreground tabular-nums">{value}</span>;
  }

  const refreshing = vacancies.isFetching || rankingQuery.isFetching;
  const incompleteData =
    Boolean(projection) &&
    !isRankingInitialLoad &&
    !isRankingPlaceholder &&
    openVacancyIds.length > 0 &&
    (rankingQuery.isError || projection!.partialTopData || projection!.shortlisted === null);

  return (
    <WorkspacePage section="Dashboard">
      <header className="page-header">
        <div>
          <h1>Dashboard</h1>
          <p className="mt-1 text-[13px] text-secondary">Triage open recruitment work and track review readiness.</p>
        </div>
        <div className="action-row">
          <Button
            type="button"
            variant="outline"
            disabled={refreshing}
            onClick={handleRefresh}
          >
            <RefreshCw className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
            {refreshing ? 'Refreshing…' : 'Refresh'}
          </Button>
          <Link href="/vacancies?create=1" className={buttonVariants()}>
            <Plus className="size-4" strokeWidth={1.65} aria-hidden="true" />
            New vacancy
          </Link>
        </div>
      </header>

      {vacancies.isError && !vacancies.data && (
        <section className="workspace-card workspace-section mb-6 action-row" aria-label="Dashboard unavailable">
          <p role="alert" className="feedback feedback-error">Dashboard data could not be loaded.</p>
          <Button variant="outline" disabled={vacancies.isFetching} onClick={() => vacancies.refetch()}>
            Retry dashboard
          </Button>
        </section>
      )}

      {vacancies.isError && vacancies.data && (
        <div className="mb-4 action-row">
          <p role="alert" className="feedback feedback-error">Vacancy data could not be refreshed. Showing last loaded results.</p>
          <Button variant="outline" size="sm" disabled={vacancies.isFetching} onClick={() => vacancies.refetch()}>
            Retry
          </Button>
        </div>
      )}

      {incompleteData && (
        <p role="status" className="feedback feedback-warning mb-4">
          Some ranking metrics are unavailable right now. Showing known items below.
        </p>
      )}

      {projection && (projection.processing ?? 0) > 0 && workerHealth.data?.worker === 'unavailable' && (
        <p role="status" className="feedback feedback-warning mb-4">
          Background worker is unavailable
          {workerHealth.data.oldest_queued_age_seconds != null
            ? ` (oldest queued job waiting ${workerHealth.data.oldest_queued_age_seconds}s)`
            : ''}
          . Queued CVs and rankings are retained and will finish automatically once the worker restarts.
        </p>
      )}

      {(!vacancies.isError || vacancies.data) && (
        <div className="grid gap-6">
          <section
            aria-label="Workspace metrics"
            className="grid grid-cols-2 border-y border-border md:grid-cols-4 md:divide-x md:divide-border"
          >
            <div className="border-b border-border px-0 py-4 pr-4 md:border-b-0 md:px-5 md:first:pl-0">
              <p className="text-xs font-medium text-secondary">Open vacancies</p>
              <div className="mt-1">{renderMetricValue(projection?.openVacancies, vacancies.isPending && !vacancies.data)}</div>
            </div>
            <div className="border-b border-border px-0 py-4 pl-4 md:border-b-0 md:px-5">
              <p className="text-xs font-medium text-secondary">Ranked applicants</p>
              <div className="mt-1">
                {renderMetricValue(
                  rankingQuery.isError && !rankingQuery.data ? null : projection?.ranked,
                  (vacancies.isPending && !vacancies.data) ||
                    isRankingInitialLoad ||
                    (isRankingPlaceholder && projection?.ranked === null),
                )}
              </div>
            </div>
            <div className="px-0 py-4 pr-4 md:px-5">
              <p className="text-xs font-medium text-secondary">Processing</p>
              <div className="mt-1">
                {renderMetricValue(
                  rankingQuery.isError && !rankingQuery.data ? null : projection?.processing,
                  (vacancies.isPending && !vacancies.data) ||
                    isRankingInitialLoad ||
                    (isRankingPlaceholder && projection?.processing === null),
                )}
              </div>
            </div>
            <div className="px-0 py-4 pl-4 md:px-5 md:last:pr-0">
              <p className="text-xs font-medium text-secondary">Shortlisted</p>
              <div className="mt-1">
                {renderMetricValue(
                  rankingQuery.isError && !rankingQuery.data ? null : projection?.shortlisted,
                  (vacancies.isPending && !vacancies.data) ||
                    isRankingInitialLoad ||
                    (isRankingPlaceholder && projection?.shortlisted === null),
                )}
              </div>
            </div>
          </section>

          {projection && vacancies.data && vacancies.data.length === 0 && (
            <section className="workspace-card workspace-section flex flex-col items-start gap-2" aria-label="Getting started">
              <h2>Start your first recruitment workflow</h2>
              <p className="text-[13px] text-secondary">
                Create a vacancy, define evaluation criteria, and upload applicant CVs or add candidates manually.
              </p>
              <Link href="/vacancies?create=1" className={buttonVariants({ variant: 'outline' })}>
                <Plus className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
                Create a vacancy
              </Link>
            </section>
          )}

          <div className="grid gap-6 lg:grid-cols-[minmax(0,1.65fr)_minmax(280px,1fr)] lg:items-start">
            <div className="grid gap-6">
              <section className="workspace-card" aria-labelledby="needs-attention-heading">
                <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
                  <h2 id="needs-attention-heading">Needs attention</h2>
                  {projection && (
                    <span className="metadata tabular-nums">
                      {projection.attention.length} {projection.attention.length === 1 ? 'item' : 'items'}
                    </span>
                  )}
                </div>

                {vacancies.isPending && !vacancies.data ? (
                  <p role="status" className="workspace-section text-secondary">Loading attention items…</p>
                ) : projection && projection.attention.length > 0 ? (
                  <ul className="divide-y divide-border">
                    {projection.attention.map((item) => {
                      const isCriteria = item.kind === 'criteria';
                      const isExtractionFailed = item.kind === 'extraction_failed';
                      const href = isCriteria
                        ? vacancyHref(item.vacancy.id, { tab: 'criteria' })
                        : vacancyHref(item.vacancy.id, {
                            tab: 'applicants',
                            filter: isExtractionFailed ? 'extraction_failed' : 'needs_file',
                          });
                      return (
                        <li key={`${item.vacancy.id}:${item.kind}`}>
                          <Link
                            href={href}
                            className="flex items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-hover max-md:min-h-11"
                          >
                            <div className="flex min-w-0 items-start gap-3">
                              {isCriteria ? (
                                <ListChecks className="mt-0.5 size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                              ) : isExtractionFailed ? (
                                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                              ) : (
                                <FileWarning className="mt-0.5 size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                              )}
                              <div className="min-w-0 [overflow-wrap:anywhere]">
                                <p className="text-[13px] font-semibold text-foreground">
                                  {isCriteria
                                    ? 'Criteria not configured'
                                    : isExtractionFailed
                                      ? `CV extraction failed (${item.count})`
                                      : `CVs need attention (${item.count})`}
                                </p>
                                <p className="metadata mt-0.5">
                                  {isExtractionFailed
                                    ? `${item.vacancy.title} · Check AI settings or retry`
                                    : item.vacancy.title}
                                </p>
                              </div>
                            </div>
                            <ChevronRight className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <div className="workspace-section text-[13px] text-secondary">
                    <p>All caught up. No open vacancies need criteria setup or file recovery.</p>
                  </div>
                )}
              </section>

              <section className="workspace-card" aria-labelledby="ready-for-review-heading">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
                  <div>
                    <h2 id="ready-for-review-heading">Ready for review</h2>
                    <p className="metadata mt-0.5">Drawn from unshortlisted top matches on current active criteria.</p>
                  </div>
                  <Link href="/vacancies" className={buttonVariants({ variant: 'ghost', size: 'sm' })}>
                    View vacancies
                    <ArrowRight className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
                  </Link>
                </div>

                {(vacancies.isPending && !vacancies.data) || isRankingInitialLoad ? (
                  <p role="status" className="workspace-section text-secondary">Loading top matches…</p>
                ) : projection && projection.ready.length > 0 ? (
                  <ul className="divide-y divide-border">
                    {projection.ready.map(({ vacancy, applicant }) => {
                      const pct = Math.min(100, Math.max(0, applicant.score ?? 0));
                      return (
                        <li key={`${vacancy.id}:${applicant.application_id}`}>
                          <Link
                            href={vacancyHref(vacancy.id, {
                              tab: 'applicants',
                              applicationId: applicant.application_id,
                            })}
                            className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-hover max-md:min-h-11"
                          >
                            <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                              <p className="text-[13px] font-semibold text-foreground">{applicant.name}</p>
                              <p className="metadata mt-0.5">{vacancy.title}</p>
                            </div>
                            <div className="flex items-center gap-3">
                              <div className="flex items-center gap-2 tabular-nums">
                                <span className="text-[13px] font-semibold text-foreground">{applicant.score}/100</span>
                                <div className="progress-track w-14" aria-hidden="true">
                                  <div className="progress-fill" style={{ width: `${pct}%` }} />
                                </div>
                              </div>
                              <ChevronRight className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                            </div>
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <div className="workspace-section text-[13px] text-secondary">
                    <p>No unshortlisted top matches are ready for review.</p>
                  </div>
                )}
              </section>
            </div>

            <section className="workspace-card" aria-labelledby="recent-activity-heading">
              <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
                <h2 id="recent-activity-heading">Recent activity</h2>
                <span className="metadata">Latest</span>
              </div>

              {vacancies.isPending && !vacancies.data ? (
                <p role="status" className="workspace-section text-secondary">Loading recent activity…</p>
              ) : projection && projection.activity.length > 0 ? (
                <ul className="divide-y divide-border">
                  {projection.activity.map((event) => {
                    const isCreated = event.kind === 'created';
                    const href = isCreated
                      ? vacancyHref(event.vacancy.id, { tab: 'overview' })
                      : vacancyHref(event.vacancy.id, { tab: 'criteria' });
                    return (
                      <li key={`${event.vacancy.id}:${event.kind}:${event.at}`}>
                        <Link
                          href={href}
                          className="flex items-start justify-between gap-3 px-4 py-3 transition-colors hover:bg-hover max-md:min-h-11"
                        >
                          <div className="flex min-w-0 items-start gap-3">
                            <Clock className="mt-0.5 size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                            <div className="min-w-0 [overflow-wrap:anywhere]">
                              <p className="text-[13px] font-medium text-foreground">
                                {isCreated
                                  ? 'Vacancy created'
                                  : `Criteria activated${event.vacancy.active_criteria ? ` · Version ${event.vacancy.active_criteria.ordinal}` : ''}`}
                              </p>
                              <p className="metadata mt-0.5">{event.vacancy.title}</p>
                              <time className="metadata block" dateTime={event.at}>
                                {new Date(event.at).toLocaleString()}
                              </time>
                            </div>
                          </div>
                          <ChevronRight className="mt-0.5 size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <div className="workspace-section text-[13px] text-secondary">
                  <p>No workspace activity recorded yet.</p>
                </div>
              )}
            </section>
          </div>
        </div>
      )}

      {showDemo && (
        <section className="workspace-card workspace-section mt-6 grid gap-3" aria-labelledby="synthetic-demo-heading">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 id="synthetic-demo-heading">Synthetic demo</h2>
              <p className="metadata mt-0.5">Load the bundled Software Engineer role and sample CVs for local testing.</p>
            </div>
            <div className="action-row">
              <span data-testid="demo-mode-badge" className="text-xs font-medium text-secondary">Synthetic demo</span>
              <Button variant="outline" disabled={demo.isPending} onClick={() => demo.mutate()}>
                {demo.isPending ? 'Opening demo…' : 'Open Software Engineer demo'}
              </Button>
            </div>
          </div>
          {demo.isError && (
            <p role="alert" className="feedback feedback-error">
              {demo.error instanceof ApiError ? demo.error.message : 'The demo is unavailable.'}
            </p>
          )}
        </section>
      )}
    </WorkspacePage>
  );
}
