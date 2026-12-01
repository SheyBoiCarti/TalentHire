'use client';

import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import { BriefcaseBusiness, FileText, House, Layers, Settings, Star, Users } from 'lucide-react';
import { Suspense, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { components } from '@api-types';
import { WorkspaceStatus } from '@/components/workspace-ui';
import { request } from '@/lib/api';
import { readVacancyLocation, vacancyHref } from '@/lib/vacancy-location';

type VacancyRead = components['schemas']['VacancyRead'];

const vacancyNavigation = [
  { tab: 'overview', label: 'Overview', icon: FileText },
  { tab: 'criteria', label: 'Criteria', icon: Layers },
  { tab: 'applicants', label: 'Applicants', icon: Users },
  { tab: 'shortlist', label: 'Shortlist', icon: Star },
] as const;

function RailLink({ href, label, icon: Icon, current }: {
  href: string;
  label: string;
  icon: typeof House;
  current?: 'page' | 'location';
}) {
  return (
    <Link href={href} aria-label={label} aria-current={current} title={label}>
      <Icon className="size-[17px] shrink-0" strokeWidth={1.6} aria-hidden="true" />
      <span>{label}</span>
    </Link>
  );
}

function VacancyNavigation({ pathname }: { pathname: string }) {
  const params = useSearchParams();
  const detail = /^\/vacancies\/([^/]+)$/.exec(pathname);
  const candidate = pathname.startsWith('/candidates/');
  const vacancyId = detail?.[1] ?? (candidate ? params.get('vacancy_id') : null);
  const validVacancyId = Boolean(vacancyId && /^[\da-f-]{36}$/i.test(vacancyId));
  const vacancyQuery = useQuery({
    queryKey: ['vacancy', vacancyId],
    queryFn: () => request<VacancyRead>(`/vacancies/${vacancyId}`),
    enabled: validVacancyId,
    retry: false,
  });
  if (!vacancyId || !validVacancyId || vacancyQuery.isError) return null;
  const activeTab = candidate
    ? (params.get('from') === 'shortlist' ? 'shortlist' : 'applicants')
    : readVacancyLocation(params).tab;
  return (
    <div className="rail-context">
      <p className="rail-heading">Current vacancy</p>
      {vacancyNavigation.map(({ tab, label, icon }) => (
        <RailLink key={tab} href={vacancyHref(vacancyId, { tab })} label={label} icon={icon}
          current={activeTab === tab ? candidate ? 'location' : 'page' : undefined} />
      ))}
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">Skip to content</a>
      <header className="app-rail">
        <Link href="/" aria-label="TalentHire" className="app-brand">
          <span className="brand-mark" aria-hidden="true">T</span>
          <span>TalentHire</span>
        </Link>
        <nav aria-label="Workspace">
          <div>
            <p className="rail-heading">Recruitment</p>
            <RailLink href="/" label="Dashboard" icon={House} current={pathname === '/' ? 'page' : undefined} />
            <RailLink href="/vacancies" label="Vacancies" icon={BriefcaseBusiness} current={pathname === '/vacancies' ? 'page' : undefined} />
          </div>
          <Suspense fallback={null}><VacancyNavigation pathname={pathname} /></Suspense>
          <div className="rail-footer">
            <RailLink href="/settings" label="AI settings" icon={Settings} current={pathname === '/settings' ? 'page' : undefined} />
            <p className="rail-local"><WorkspaceStatus tone="good">Local workspace</WorkspaceStatus></p>
          </div>
        </nav>
      </header>
      <main id="main-content" tabIndex={-1}>{children}</main>
    </div>
  );
}
