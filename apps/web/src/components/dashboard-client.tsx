'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button, buttonVariants } from '@/components/ui/button';
import { ApiError, request, requestAll } from '@/lib/api';

type Health = components['schemas']['HealthRead'];
type SettingsRead = components['schemas']['SettingsRead'];
type VacancyRead = components['schemas']['VacancyRead'];
type DemoRead = components['schemas']['DemoRead'];

export interface DashboardClientProps {
  isDemo?: boolean;
}

export default function DashboardClient({ isDemo = false }: DashboardClientProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const health = useQuery({ queryKey: ['health'], queryFn: () => request<Health>('/health') });
  const settings = useQuery({ queryKey: ['settings'], queryFn: () => request<SettingsRead>('/settings') });
  const vacancies = useQuery({
    queryKey: ['vacancies'],
    queryFn: ({ signal }) => requestAll<VacancyRead>('/vacancies', signal),
  });
  const openVacancies = vacancies.data?.filter((vacancy) => vacancy.status === 'open').slice(0, 8);
  const showDemo = settings.data?.llm.supported_providers.includes('mock') ?? isDemo;
  const demo = useMutation({
    mutationFn: () => request<DemoRead>('/demo/software-engineer', { method: 'POST' }),
    onSuccess: (fixture) => {
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      void queryClient.invalidateQueries({ queryKey: ['settings'] });
      router.push(`/vacancies/${fixture.vacancy_id}`);
    },
  });

  return (
    <>
      <header className="page-header">
        <h1>Dashboard</h1>
        <Link href="/vacancies?create=1" className={buttonVariants()}>New vacancy</Link>
      </header>

      <div className="grid gap-4">
        <section className="workspace-card workspace-section" aria-labelledby="open-vacancies">
          <div className="section-header">
            <h2 id="open-vacancies">Open vacancies</h2>
            <Link href="/vacancies" className={buttonVariants({ variant: 'link' })}>View all vacancies</Link>
          </div>
          {vacancies.isPending && <p role="status" className="feedback">Loading vacancies…</p>}
          {vacancies.isError && (
            <div className="action-row">
              <p role="alert" className="feedback feedback-error">Open vacancies could not be loaded.</p>
              <Button variant="outline" disabled={vacancies.isFetching} onClick={() => vacancies.refetch()}>Retry vacancies</Button>
            </div>
          )}
          {!!openVacancies?.length && (
            <ul className="divide-y divide-border border-t border-border">
              {openVacancies.map((vacancy) => (
                <li key={vacancy.id} className="flex flex-col items-start gap-1 py-2 md:min-h-10 md:flex-row md:items-center md:justify-between md:gap-4">
                  <Link href={`/vacancies/${vacancy.id}`} className="text-link flex items-center font-medium max-md:min-h-11">{vacancy.title}</Link>
                  <span className="metadata">
                    {vacancy.active_criteria ? `Version ${vacancy.active_criteria.ordinal} active` : 'Criteria needed'}
                    {vacancy.latest_draft && ' · Draft pending'}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {openVacancies?.length === 0 && (
            <div className="action-row border-t border-border pt-3">
              <p>No open vacancies.</p>
              <Link href="/vacancies?create=1" className={buttonVariants({ variant: 'link' })}>Create a vacancy</Link>
            </div>
          )}
          <p role="status" className="metadata">
            {vacancies.data && vacancies.isFetching && 'Updating vacancies…'}
          </p>
        </section>

        <section className="workspace-card workspace-section grid gap-3" aria-labelledby="workspace-status">
          <h2 id="workspace-status">Workspace status</h2>
          <div className="action-row">
            <p role="status" className={`badge ${health.isError ? 'bg-danger-soft text-danger' : health.data ? 'bg-success-soft text-success' : 'bg-muted text-secondary'}`}>
              {health.isFetching ? 'Checking connection…' : health.isError ? 'Connection unavailable' : 'Database connected'}
            </p>
            <Button variant="outline" onClick={() => health.refetch()} disabled={health.isFetching}>Check connection</Button>
          </div>
          {showDemo && (
            <div className="grid gap-2 border-t border-border pt-3">
              <div className="action-row">
                <span data-testid="demo-mode-badge" className="badge bg-selected text-primary">Synthetic demo</span>
                <Button variant="outline" disabled={demo.isPending} onClick={() => demo.mutate()}>
                  {demo.isPending ? 'Opening demo…' : 'Open Software Engineer demo'}
                </Button>
              </div>
              {demo.isError && (
                <p role="alert" className="feedback feedback-error">
                  {demo.error instanceof ApiError ? demo.error.message : 'The demo is unavailable.'}
                </p>
              )}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
