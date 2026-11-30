'use client';

import Link from 'next/link';
import { ChevronRight } from 'lucide-react';
import type { ReactNode } from 'react';

export type BreadcrumbItem = {
  label: string;
  href?: string;
};

export function WorkspaceTop({ trail, className = '' }: { trail: BreadcrumbItem[]; className?: string }) {
  return (
    <header className={`workspace-top ${className}`}>
      <nav aria-label="Breadcrumb" className="breadcrumbs">
        {trail.map((item, index) => (
          <span key={index} className="inline-flex min-w-0 items-center gap-[9px]">
            {index > 0 && <ChevronRight className="size-[17px] shrink-0" strokeWidth={1.6} aria-hidden="true" />}
            {item.href
              ? <Link href={item.href}>{item.label}</Link>
              : <span aria-current={index === trail.length - 1 ? 'page' : undefined}>{item.label}</span>}
          </span>
        ))}
      </nav>
      <span className="workspace-avatar" aria-hidden="true">TH</span>
    </header>
  );
}

export function WorkspacePage({ section, breadcrumbs, children }: {
  section?: string;
  breadcrumbs?: BreadcrumbItem[];
  children: ReactNode;
}) {
  const trail = breadcrumbs ?? (section ? [{ label: 'Workspace' }, { label: section }] : []);
  return (
    <div className="flex min-h-full flex-col">
      <WorkspaceTop trail={trail} />
      <div className="workspace-content">{children}</div>
    </div>
  );
}
