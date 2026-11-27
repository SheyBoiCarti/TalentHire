'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Briefcase, LayoutGrid, Settings } from 'lucide-react';
import type { ReactNode } from 'react';

const primaryNavigation = [
  { href: '/', label: 'Dashboard', icon: LayoutGrid },
  { href: '/vacancies', label: 'Vacancies', icon: Briefcase },
];

const workspaceNavigation = [
  { href: '/settings', label: 'AI settings', icon: Settings },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();

  function renderNavItem({ href, label, icon: Icon }: { href: string; label: string; icon: typeof LayoutGrid }) {
    const current = pathname === href;
    const inVacancies = href === '/vacancies' && (
      pathname.startsWith('/vacancies/') || pathname.startsWith('/candidates/')
    );
    return (
      <Link key={href} href={href} aria-current={current ? 'page' : inVacancies ? 'location' : undefined}>
        <Icon className="size-[17px] shrink-0" strokeWidth={1.65} aria-hidden="true" />
        <span>{label}</span>
      </Link>
    );
  }

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">Skip to content</a>
      <header className="app-rail">
        <Link href="/" className="app-brand">TalentHire</Link>
        <nav aria-label="Workspace" className="flex flex-wrap gap-1 lg:flex-1 lg:flex-col lg:gap-0">
          <div className="flex flex-wrap gap-1 lg:flex-col">
            <span className="hidden px-2.5 pb-1.5 text-[11px] font-medium text-secondary lg:block" aria-hidden="true">
              Recruitment
            </span>
            {primaryNavigation.map(renderNavItem)}
          </div>
          <div className="flex flex-wrap gap-1 lg:mt-auto lg:flex-col lg:border-t lg:border-border lg:pt-3">
            <span className="hidden px-2.5 pb-1.5 text-[11px] font-medium text-secondary lg:block" aria-hidden="true">
              Workspace
            </span>
            {workspaceNavigation.map(renderNavItem)}
          </div>
        </nav>
      </header>
      <main id="main-content" tabIndex={-1}>{children}</main>
    </div>
  );
}
