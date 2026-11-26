/**
 * Semantic color design tokens and badge style definitions.
 * Resolves ISSUE-043.
 */

export const badgeTokens = {
  success: 'bg-success-soft text-success border-border',
  info: 'bg-selected text-primary border-border',
  warning: 'bg-warning-soft text-warning border-border',
  warningSubtle: 'bg-warning-soft text-warning border-border',
  error: 'bg-danger-soft text-danger border-border',
  neutral: 'bg-muted text-secondary border-border',
  draft: 'bg-selected text-primary border-border',
  muted: 'bg-muted text-secondary border-border',
} as const;

export type BadgeVariant = keyof typeof badgeTokens;

export function getBadgeClass(variant: BadgeVariant): string {
  return badgeTokens[variant] ?? badgeTokens.neutral;
}
