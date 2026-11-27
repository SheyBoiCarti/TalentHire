'use client';

import Link from 'next/link';
import { ChevronRight } from 'lucide-react';
import type { ReactNode } from 'react';

export type BreadcrumbItem = {
  label: string;
  href?: string;
};

/**
 * Shared route container that renders the flush 52px contextual bar
 * above the 1360px responsive content gutters.
 */
export function WorkspacePage({
  section,
  breadcrumbs,
  children,
}: {
  section?: string;
  breadcrumbs?: BreadcrumbItem[];
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-full flex-col">
      <div className="sticky top-0 z-10 flex min-h-[52px] items-center border-b border-border bg-surface px-4 md:px-6 lg:px-8">
        {breadcrumbs && breadcrumbs.length > 0 ? (
          <nav aria-label="Breadcrumb" className="breadcrumbs flex min-w-0 flex-wrap items-center gap-1.5 text-[13px] text-secondary">
            {breadcrumbs.map((item, index) => (
              <span key={`${item.label}-${index}`} className="inline-flex min-w-0 items-center gap-1.5">
                {index > 0 && (
                  <ChevronRight className="size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                )}
                {item.href ? (
                  <Link href={item.href} className="inline-flex items-center font-medium text-secondary hover:text-foreground hover:underline underline-offset-3 max-md:min-h-11">
                    {item.label}
                  </Link>
                ) : (
                  <span
                    aria-current={index === breadcrumbs.length - 1 ? 'page' : undefined}
                    className="truncate font-semibold text-foreground"
                  >
                    {item.label}
                  </span>
                )}
              </span>
            ))}
          </nav>
        ) : section ? (
          <span className="text-[13px] font-semibold text-foreground">{section}</span>
        ) : null}
      </div>
      <div className="mx-auto w-full max-w-[1360px] flex-1 px-4 py-5 md:px-6 md:py-6 lg:px-8 lg:py-8">
        {children}
      </div>
    </div>
  );
}
