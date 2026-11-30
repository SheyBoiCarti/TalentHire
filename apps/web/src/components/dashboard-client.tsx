'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMemo } from 'react';
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  ChevronRight,
  Briefcase,
  Layers,
  Users,
  FileWarning,
  ListChecks,
  Plus,
  RefreshCw,
} from 'lucide-react';
import type { components } from '@api-types';
import { Button, buttonVariants } from '@/components/ui/button';
import { WorkspacePage } from '@/components/workspace-page';
import { WorkspaceScore, WorkspaceStatus } from '@/components/workspace-ui';
import { ApiError, request, requestAll } from '@/lib/api';
import { loadDashboardRanking, loadVacancyApplicantCounts, projectDashboard } from '@/lib/dashboard';
import { formatDisplayDate, formatShortDisplayDate } from '@/lib/format';
import { vacancyHref } from '@/lib/vacancy-location';

type SettingsRead = components['schemas']['SettingsRead'];
type VacancyRead = components['schemas']['VacancyRead'];
type DemoRead = components['schemas']['DemoRead'];
type WorkerHealthRead = components['schemas']['WorkerHealthRead'];
type RankingPage = components['schemas']['RankingPage'];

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

  const applicantCounts = useQuery({
    queryKey: ['vacancy-applicant-counts', openVacancyIds],
    queryFn: ({ signal }) => loadVacancyApplicantCounts(openVacancyIds, signal),
    enabled: vacancies.isSuccess,
    refetchOnWindowFocus: true,
  });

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
  const demoFixture = useQuery({
    queryKey: ['software-engineer-demo'],
    queryFn: () => request<DemoRead>('/demo/software-engineer'),
    enabled: showDemo,
    retry: false,
  });
  const demoVacancyExists = Boolean(
    demoFixture.data && vacancies.data?.some((vacancy) => vacancy.id === demoFixture.data.vacancy_id),
  );

  const demo = useMutation({
    mutationFn: () => request<DemoRead>('/demo/software-engineer', { method: 'POST' }),
    onSuccess: (fixture) => {
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      void queryClient.invalidateQueries({ queryKey: ['settings'] });
      router.push(vacancyHref(fixture.vacancy_id, { tab: 'overview' }));
    },
  });

  function handleRefresh() {
    void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
    void queryClient.invalidateQueries({ queryKey: ['dashboard-ranking'] });
    void queryClient.invalidateQueries({ queryKey: ['vacancy-applicant-counts'] });
  }

  const hasVacancies = vacancies.data !== undefined;
  const isRankingInitialLoad = hasVacancies && openVacancyIds.length > 0 && rankingQuery.isPending && !rankingQuery.data;
  const isRankingPlaceholder = hasVacancies && openVacancyIds.length > 0 && rankingQuery.isPlaceholderData;
  const projection = useMemo(() => {
    if (!vacancies.data) return null;
    return projectDashboard(vacancies.data, rankingQuery.data ?? []);
  }, [vacancies.data, rankingQuery.data]);

  const singleNoCvVacancyIds = useMemo(
    () =>
      (projection?.attention ?? [])
        .filter((item) => item.kind === 'no_cv' && item.count === 1)
        .map((item) => item.vacancy.id),
    [projection?.attention],
  );
  const noCvNamesQueries = useQueries({
    queries: singleNoCvVacancyIds.map((vacancyId) => ({
      queryKey: ['dashboard-no-cv-name', vacancyId],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        request<RankingPage>(`/vacancies/${vacancyId}/ranking?mode=all&limit=50`, { signal }),
      select: (page: RankingPage) => page.applicants.find((applicant) => applicant.state === 'no_cv')?.name ?? null,
    })),
  });
  const noCvNameByVacancy = useMemo(() => {
    const map = new Map<string, string>();
    singleNoCvVacancyIds.forEach((id, idx) => {
      const candidateName = noCvNamesQueries[idx]?.data;
      if (candidateName) map.set(id, candidateName);
    });
    return map;
  }, [noCvNamesQueries, singleNoCvVacancyIds]);

  const workerHealth = useQuery({
    queryKey: ['worker-health'],
    queryFn: ({ signal }) => request<WorkerHealthRead>('/health/worker', { signal }),
    enabled: Boolean(projection && (projection.processing ?? 0) > 0),
    refetchInterval: projection && (projection.processing ?? 0) > 0 ? 5000 : false,
  });

  const totalApplicants = openVacancyIds.every((id) => applicantCounts.data?.[id] !== undefined)
    ? openVacancyIds.reduce((total, id) => total + (applicantCounts.data?.[id] ?? 0), 0)
    : null;
  const rankingLoading = vacancies.isPending || isRankingInitialLoad || isRankingPlaceholder;
  const closedCount = (vacancies.data?.length ?? 0) - openVacancyIds.length;
  const metrics = [
    { label: 'Open vacancies', value: projection?.openVacancies, loading: vacancies.isPending, detail: `${closedCount} closed ${closedCount === 1 ? 'vacancy' : 'vacancies'}` },
    { label: 'Applicants', value: totalApplicants, loading: vacancies.isPending || (openVacancyIds.length > 0 && applicantCounts.isPending), detail: 'Across open vacancies' },
    { label: 'Ready for review', value: projection && !projection.partialTopData ? projection.ready.length : null, loading: rankingLoading, detail: 'Among current top matches' },
    { label: 'Shortlisted', value: projection?.shortlisted, loading: rankingLoading, detail: 'Across open vacancies' },
  ];

  const attentionCount = projection ? projection.attention.length + projection.ready.length : 0;
  const refreshing = vacancies.isFetching || rankingQuery.isFetching || applicantCounts.isFetching;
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
          <p className="mt-1 text-[13px] text-secondary">A summary of your recruitment work.</p>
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
        <div className="grid gap-[30px]">
          <section aria-label="Workspace metrics" className="metric-strip">
            {metrics.map(({ label, value, loading, detail }) => (
              <div key={label}>
                <p className="metadata">{label}</p>
                <strong className="metric-value" data-unavailable={!loading && value == null ? true : undefined}>
                  {loading ? '…' : value ?? 'Unavailable'}
                </strong>
                <p className="metadata">{detail}</p>
              </div>
            ))}
          </section>

          {projection && vacancies.data?.length === 0 && (
            <section className="workspace-card workspace-section flex flex-col items-start gap-2" aria-label="Getting started">
              <h2>Start your first recruitment workflow</h2>
              <p className="text-secondary">Create a vacancy, define evaluation criteria, and upload applicant CVs or add candidates manually.</p>
              <Link href="/vacancies?create=1" className={buttonVariants({ variant: 'outline' })}>
                <Plus className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                Create a vacancy
              </Link>
            </section>
          )}

          <div className="workspace-split">
            <div className="section-stack">
              <section aria-labelledby="needs-attention-heading">
                <div className="section-header">
                  <h2 id="needs-attention-heading">Needs attention</h2>
                  {projection && <span className="metadata">{attentionCount} {attentionCount === 1 ? 'item' : 'items'}</span>}
                </div>
                {vacancies.isPending ? (
                  <p role="status" className="metadata">Loading attention items…</p>
                ) : (
                  <div>
                    {projection?.attention.map((item) => {
                      const isCriteria = item.kind === 'criteria';
                      const isExtractionFailed = item.kind === 'extraction_failed';
                      const needsCv = item.kind === 'no_cv';
                      const href = isCriteria
                        ? vacancyHref(item.vacancy.id, { tab: 'criteria' })
                        : vacancyHref(item.vacancy.id, { tab: 'applicants', filter: needsCv ? 'no_cv' : isExtractionFailed ? 'extraction_failed' : 'needs_file' });
                      const Icon = isCriteria ? ListChecks : isExtractionFailed ? AlertTriangle : FileWarning;
                      const noCvCandidate = needsCv ? noCvNameByVacancy.get(item.vacancy.id) : undefined;
                      const subtitle = isExtractionFailed
                        ? `${item.vacancy.title} · Check AI settings or retry`
                        : noCvCandidate
                          ? `${noCvCandidate} · ${item.vacancy.title}`
                          : item.vacancy.title;
                      return (
                        <Link key={`${item.vacancy.id}:${item.kind}`} href={href} className="workspace-task hover:bg-hover">
                          <span className="workspace-task-icon"><Icon className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /></span>
                          <span>
                            <strong>{isCriteria ? 'Criteria not configured' : isExtractionFailed ? `CV extraction failed (${item.count})` : needsCv ? item.count === 1 ? 'Candidate needs a CV' : `${item.count} candidates need CVs` : `CVs need attention (${item.count})`}</strong>
                            <span className="metadata block">{subtitle}</span>
                          </span>
                          <span className="inline-flex items-center justify-end gap-2">Review <ChevronRight className="size-[17px] shrink-0" strokeWidth={1.6} aria-hidden="true" /></span>
                        </Link>
                      );
                    })}
                    <section aria-label="Ready for review">
                      {rankingLoading ? (
                        <p role="status" className="metadata">Loading top matches…</p>
                      ) : projection?.ready.length ? (
                        projection.ready.map(({ vacancy, applicant }) => (
                          <Link key={applicant.application_id}
                            href={vacancyHref(vacancy.id, { tab: 'applicants', applicationId: applicant.application_id })}
                            className="workspace-task hover:bg-hover">
                            <span className="workspace-task-icon"><Users className="size-[17px] text-primary" strokeWidth={1.6} aria-hidden="true" /></span>
                            <span><strong>{applicant.name}</strong><span className="metadata block">{vacancy.title} · Ready for review</span></span>
                            <span className="inline-flex items-center justify-end gap-2">
                              <WorkspaceScore score={applicant.score ?? 0}>{applicant.score}/100</WorkspaceScore>
                              <ChevronRight className="size-[17px] shrink-0" strokeWidth={1.6} aria-hidden="true" />
                            </span>
                          </Link>
                        ))
                      ) : projection && projection.attention.length === 0 ? (
                        <p className="metadata py-3">No unshortlisted top matches are ready for review.</p>
                      ) : null}
                    </section>
                  </div>
                )}
              </section>

              <section aria-labelledby="open-vacancies-heading">
                <div className="section-header">
                  <h2 id="open-vacancies-heading">Open vacancies</h2>
                  <Link href="/vacancies" className="text-link inline-flex items-center gap-[7px]">
                    <ArrowRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> View vacancies
                  </Link>
                </div>
                <div className="workspace-table-wrap">
                  <table className="workspace-table stacked-table vacancy-list" aria-labelledby="open-vacancies-heading">
                    <thead><tr><th scope="col">Vacancy</th><th scope="col" className="w-[19%]">Applicants</th><th scope="col" className="w-[31%]">Criteria</th><th scope="col" className="w-[46px]"><span className="sr-only">Open</span></th></tr></thead>
                    <tbody>
                      {vacancies.data?.filter((vacancy) => vacancy.status === 'open').map((vacancy) => {
                        const href = vacancyHref(vacancy.id, { tab: 'overview' });
                        return (
                          <tr
                            key={vacancy.id}
                            className="cursor-pointer"
                            onClick={(event) => {
                              const target = event.target as HTMLElement;
                              if (target.closest('a, button')) return;
                              router.push(href);
                            }}
                          >
                            <td><Link href={href} className="font-semibold hover:text-primary">{vacancy.title}</Link><p className="metadata mt-1">Opened {formatDisplayDate(vacancy.created_at)}</p></td>
                            <td className="tabular-nums"><span className="cell-label">Applicants </span>{applicantCounts.data?.[vacancy.id] ?? (applicantCounts.isPending ? '…' : '—')}</td>
                            <td><WorkspaceStatus tone={vacancy.active_criteria ? 'good' : 'warning'}>{vacancy.active_criteria ? `Version ${vacancy.active_criteria.ordinal} active` : 'Criteria needed'}</WorkspaceStatus></td>
                            <td><Link href={href} aria-label={`Open ${vacancy.title}`}><ChevronRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /></Link></td>
                          </tr>
                        );
                      })}
                      {openVacancyIds.length === 0 && <tr><td colSpan={4} className="text-secondary">{vacancies.isPending ? 'Loading vacancies…' : 'No open vacancies.'}</td></tr>}
                    </tbody>
                  </table>
                </div>
                {projection && (projection.ranked !== null || projection.processing !== null) && (
                  <p className="metadata mt-2">{projection.ranked ?? '—'} ranked · {projection.processing ?? '—'} processing</p>
                )}
              </section>
            </div>

            <div className="section-stack">
              <section aria-labelledby="recent-activity-heading">
                <h2 id="recent-activity-heading" className="section-header">Recent activity</h2>
                {vacancies.isPending ? (
                  <p role="status" className="metadata">Loading recent activity…</p>
                ) : projection?.activity.length ? (
                  <div>
                    {projection.activity.map(({ kind, vacancy, at }) => {
                      const created = kind === 'created';
                      const Icon = created ? Briefcase : Layers;
                      return (
                        <Link key={`${vacancy.id}:${kind}:${at}`} href={vacancyHref(vacancy.id, { tab: created ? 'overview' : 'criteria' })}
                          className="workspace-activity hover:bg-hover">
                          <Icon className="mt-[3px] size-[17px] shrink-0 text-icon" strokeWidth={1.6} aria-hidden="true" />
                          <span className="min-w-0 flex-1">
                            <span>{created ? 'Vacancy created' : `Criteria version ${vacancy.active_criteria?.ordinal} activated`}</span>
                            <span className="metadata block">{vacancy.title}</span>
                          </span>
                          <time className="shrink-0 text-[11px] text-secondary" dateTime={at}>
                            {formatShortDisplayDate(at)}
                          </time>
                        </Link>
                      );
                    })}
                  </div>
                ) : <p className="metadata">No workspace activity recorded yet.</p>}
              </section>

              <section aria-labelledby="workspace-setup-heading">
                <h2 id="workspace-setup-heading" className="section-header">Workspace setup</h2>
                <div className="workspace-card workspace-section">
                  {([['Language model', settings.data?.llm], ['Embedding model', settings.data?.embedding]] as const).map(([label, state]) => (
                    <div key={label} className="workspace-kv">
                      <span>{label}</span>
                      <WorkspaceStatus tone={state?.ready ? 'good' : undefined}>
                        {state ? state.ready ? 'Configured' : 'Not configured' : settings.isPending ? 'Loading…' : 'Unavailable'}
                      </WorkspaceStatus>
                    </div>
                  ))}
                  <Link href="/settings" className="mt-4 inline-flex items-center gap-[7px] text-link">
                    <ArrowRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Manage AI settings
                  </Link>
                </div>
              </section>
            </div>
          </div>
        </div>
      )}

      {showDemo && (
        <section className="workspace-card workspace-section mt-6 grid gap-3" aria-labelledby="synthetic-demo-heading">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 id="synthetic-demo-heading">Synthetic demo</h2>
              <p className="metadata mt-0.5">
                {demoVacancyExists
                  ? 'The Software Engineer demo role is in this workspace. Open it to activate criteria or upload bundled sample CVs from Applicants.'
                  : 'Create the bundled Software Engineer role and criteria draft, then download or upload bundled sample CVs from Applicants.'}
              </p>
            </div>
            <div className="action-row">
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
