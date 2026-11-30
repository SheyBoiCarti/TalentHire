const DATE_FORMAT = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
});

const SHORT_DATE_FORMAT = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
});

const DATE_TIME_FORMAT = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

function toValidDate(value: string | Date): Date | null {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDisplayDate(value: string | Date): string {
  const date = toValidDate(value);
  return date ? DATE_FORMAT.format(date) : String(value);
}

export function formatShortDisplayDate(value: string | Date): string {
  const date = toValidDate(value);
  return date ? SHORT_DATE_FORMAT.format(date) : String(value);
}

export function formatDisplayDateTime(value: string | Date): string {
  const date = toValidDate(value);
  return date ? DATE_TIME_FORMAT.format(date) : String(value);
}

export function formatSourceSpan(blockId: string): string {
  const pdfPage = /^pdf:p(\d+):/.exec(blockId)?.[1];
  if (pdfPage) return `Page ${pdfPage}`;
  const docxPara = /^docx:p(\d+)/.exec(blockId)?.[1];
  if (docxPara) return `Section ${docxPara}`;
  return 'CV passage';
}

const REASON_CODE_LABELS: Record<string, string> = {
  no_evidence: 'No supporting CV evidence found',
  semantic_only: 'Related passage found — confirm match',
  exact_match: 'Direct evidence match',
  explicit_presence: 'Skill found in extracted profile',
  skill_present: 'Skill found in extracted profile',
  skill_in_context: 'Skill demonstrated with required context',
  work_evidence_matched: 'Demonstrated requirement matched',
  work_evidence_demonstrated: 'Requirement established by cited CV passage',
  work_evidence_related: 'Related CV passage found — review required',
  work_evidence_unavailable: 'AI model settings required to evaluate this requirement',
  work_evidence_unverified: 'Proposed evidence could not be verified in the CV',
  ai_provider_required: 'AI provider required',
  credential_matched: 'Credential found in extracted profile',
  minimum_demonstrated: 'Minimum duration requirement met',
  below_minimum: 'Minimum duration requirement not met',
  threshold_uncertain: 'Duration threshold unclear — review dates or work type',
  no_demonstrated_months: 'No qualifying dated work experience found',
  duration_met: 'Minimum duration requirement met',
  duration_unmet: 'Minimum duration requirement not met',
  contradicted: 'Contradicted by CV evidence',
  conflicting_evidence: 'Conflicting evidence across CV entries',
  needs_review: 'Requires manual review',
  missing_evidence: 'No source excerpt cited',
};

export function formatReasonCode(code: string | null | undefined): string {
  if (!code) return 'Evaluation complete';
  const mapped = REASON_CODE_LABELS[code];
  if (mapped) return mapped;
  const words = code.replaceAll('_', ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : 'Evaluation complete';
}

export function formatScoringVersion(version: string | null | undefined): string {
  if (!version) return 'Standard scoring';
  const parts = version.split(':').map((part) => part.replaceAll('_', ' ').trim()).filter(Boolean);
  if (parts.length === 0) return 'Standard scoring';
  return parts
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' · ');
}
