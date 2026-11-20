/**
 * Semantic color design tokens and badge style definitions.
 * Resolves ISSUE-043.
 */

export const badgeTokens = {
  success: 'bg-[#e9f5ed] text-[#245346] border-[#b2d9be]',
  info: 'bg-[#eef4f0] text-[#2c5e43] border-[#bcdbc7]',
  warning: 'bg-[#fff9e6] text-[#8a6d3b] border-[#e0cf87]',
  warningSubtle: 'bg-[#fff2e8] text-[#a05e2d] border-[#e0b087]',
  error: 'bg-[#fdf4ee] text-[#9e4b3e] border-[#e5c9b8]',
  neutral: 'bg-[#f4f6f3] text-[#6e7f71] border-[#dce2d9]',
  draft: 'bg-[#f4f7f2] text-[#4f6b5c] border-[#dce5d9]',
  muted: 'bg-[#f7f7f7] text-[#737373] border-[#e5e5e5]',
} as const;

export type BadgeVariant = keyof typeof badgeTokens;

export function getBadgeClass(variant: BadgeVariant): string {
  return badgeTokens[variant] ?? badgeTokens.neutral;
}
