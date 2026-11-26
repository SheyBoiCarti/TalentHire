'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import type { ReactNode } from 'react';

const navigation = [
  { href: '/', label: 'Dashboard' },
  { href: '/vacancies', label: 'Vacancies' },
  { href: '/settings', label: 'AI settings' },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">Skip to content</a>
      <header className="app-rail">
        <Link href="/" className="app-brand">TalentHire</Link>
        <nav aria-label="Workspace">
          {navigation.map(({ href, label }) => {
            const current = pathname === href;
            const inVacancies = href === '/vacancies' && (
              pathname.startsWith('/vacancies/') || pathname.startsWith('/candidates/')
            );
            return (
              <Link key={href} href={href} aria-current={current ? 'page' : inVacancies ? 'location' : undefined}>
                {label}
              </Link>
            );
          })}
        </nav>
      </header>
      <main id="main-content" tabIndex={-1}>{children}</main>
    </div>
  );
}
