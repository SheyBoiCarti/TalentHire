import { Search } from 'lucide-react';
import type { ComponentProps, ReactNode } from 'react';

export function WorkspaceStatus({ children, tone }: {
  children: ReactNode;
  tone?: 'good' | 'warning' | 'bad';
}) {
  return <span className="workspace-status" data-tone={tone}><i aria-hidden="true" />{children}</span>;
}

export function WorkspaceAvatar({ name }: { name: string }) {
  const initials = name.trim().split(/\s+/).slice(0, 2).map((word) => Array.from(word)[0]).join('').toUpperCase();
  return <span className="workspace-avatar" aria-hidden="true">{initials}</span>;
}

export function WorkspaceSearch({ label, ...props }: {
  label: string;
} & Pick<ComponentProps<'input'>, 'value' | 'onChange' | 'maxLength'>) {
  return (
    <label className="workspace-search">
      <Search className="pointer-events-none absolute top-1/2 left-2.5 size-[17px] -translate-y-1/2" strokeWidth={1.6} aria-hidden="true" />
      <input {...props} type="search" placeholder={label} aria-label={label} className="field field-with-icon" />
    </label>
  );
}

export function WorkspaceScore({ score, children }: { score: number; children?: ReactNode }) {
  const width = Math.min(100, Math.max(0, score));
  return (
    <span className="workspace-score">
      {children ?? score}
      <span className="progress-track" aria-hidden="true">
        <span className="progress-fill block" style={{ width: `${width}%` }} />
      </span>
    </span>
  );
}
