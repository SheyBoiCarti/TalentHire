'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';

type Health = components['schemas']['HealthRead'];
type SettingsRead = components['schemas']['SettingsRead'];
type DemoRead = components['schemas']['DemoRead'];

export interface DashboardClientProps {
  isDemo?: boolean;
}

export default function DashboardClient({ isDemo = false }: DashboardClientProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const health = useQuery({ queryKey: ['health'], queryFn: () => request<Health>('/health') });
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => request<SettingsRead>('/settings'),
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

  return (
    <main>
      <header className="masthead">
        <Link href="/" aria-label="TalentVector home" className="wordmark">
          <span className="brand-mark" aria-hidden="true">tv</span>
          TalentVector
        </Link>
        <nav className="flex items-center gap-5 text-xs text-[#667267]" aria-label="Workspace">
          <Link href="/vacancies">Vacancies</Link>
          <Link href="/settings">AI settings</Link>
          <span className="local-label"><span /> Local workspace</span>
          {showDemo && (
            <span
              data-testid="demo-mode-badge"
              className="rounded bg-[#e8f3ec] px-2 py-0.5 text-xs font-semibold text-[#245346]"
            >
              Synthetic demo
            </span>
          )}
        </nav>
      </header>
      <section className="intro">
        <p className="eyebrow">A FOUNDATION FOR BETTER DECISIONS</p>
        <h1>Your local hiring workspace</h1>
        <p className="lede">
          A clearer view of candidate evidence.
          <br />
          A considered decision, always yours.
        </p>
      </section>
      <section className="workspace-card" aria-labelledby="status-title">
        <div className="card-heading">
          <span className="section-index">01 / WORKSPACE</span>
          <span className="phase-label">Recruitment domain</span>
        </div>
        <div className="status-layout">
          <div>
            <h2 id="status-title">A place to begin.</h2>
            <p>
              Create a vacancy, approve weighted criteria and attach explicit candidates. AI
              settings are optional and independent for each capability.
            </p>
            <p className="privacy-note">No account or AI provider is needed to start.</p>
            <div className="mt-5 flex flex-wrap gap-3">
              <Link
                href="/vacancies"
                className="rounded-md bg-[#245346] px-4 py-2 text-xs font-semibold text-white"
              >
                Open vacancies
              </Link>
              <Link
                href="/settings"
                className="rounded-md border border-[#dce2d9] px-4 py-2 text-xs font-semibold text-[#245346]"
              >
                AI settings
              </Link>
              {showDemo && (
                <Button type="button" variant="outline" disabled={demo.isPending} onClick={() => demo.mutate()}>
                  {demo.isPending ? 'Opening demo…' : 'Open Software Engineer demo'}
                </Button>
              )}
            </div>
            {demo.isError && (
              <p role="alert">{demo.error instanceof ApiError ? demo.error.message : 'The demo is unavailable.'}</p>
            )}
          </div>
          <div className="connection-panel">
            <span className="connection-label">SYSTEM CONNECTION</span>
            <p role="status" className={health.isError ? 'connection error' : 'connection'}>
              <span aria-hidden="true" />
              {health.isPending
                ? 'Checking connection…'
                : health.isError
                ? 'Connection unavailable'
                : 'Database connected'}
            </p>
            <p className="connection-detail">
              {health.isError
                ? 'Check that the local services are running, then try again.'
                : 'Your local services are responding.'}
            </p>
            <Button
              variant="outline"
              onClick={() => health.refetch()}
              disabled={health.isFetching}
            >
              Check connection <span aria-hidden="true">↗</span>
            </Button>
          </div>
        </div>
      </section>
      <footer>
        <span>Built around evidence. Guided by people.</span>
        <span>TalentVector / Local-first</span>
      </footer>
    </main>
  );
}
