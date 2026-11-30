'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Dialog } from '@base-ui/react/dialog';
import { Check, Info, Pencil, Plus } from 'lucide-react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { CriteriaRow } from '@/components/criteria-row';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';

export type Criterion = components['schemas']['CriteriaRead']['criteria'][number];
export type ProposedCriterion = components['schemas']['ProposedCriterion'];
export type Strategy = Criterion['evaluation_strategy'];
export type Priority = Criterion['priority'];
export type WorkType = components['schemas']['DurationConfig']['accepted_work_types'][number];

export const STRATEGIES: { value: Strategy; label: string }[] = [
  { value: 'skill_presence', label: 'Skill presence' },
  { value: 'skill_context', label: 'Skill in context' },
  { value: 'work_evidence', label: 'Demonstrated experience' },
  { value: 'qualification', label: 'Qualification' },
  { value: 'certification', label: 'Certification' },
  { value: 'total_work_experience', label: 'Total work experience' },
  { value: 'role_relevant_experience', label: 'Role-relevant experience' },
  { value: 'industry_specific_experience', label: 'Industry-specific experience' },
  { value: 'skill_specific_experience', label: 'Skill-specific experience' },
];

export type StrategyGuideEntry = {
  group: 'Skills & evidence' | 'Credentials' | 'Experience duration';
  definition: string;
  configUsed: string;
  example: string;
};

export const STRATEGY_GUIDE: Record<Strategy, StrategyGuideEntry> = {
  skill_presence: {
    group: 'Skills & evidence',
    definition: 'Checks whether the skill or one of its listed alternatives appears in the CV.',
    configUsed: 'Skill name and optional alternative skills.',
    example: 'Skill: SQL · Alternatives: PostgreSQL, MySQL',
  },
  skill_context: {
    group: 'Skills & evidence',
    definition: 'Requires the skill to appear within concrete work or project evidence matching required phrases.',
    configUsed: 'Skill name, alternative skills, and required evidence phrases.',
    example: 'Skill: SQL · Evidence phrases: relational database, query optimization',
  },
  work_evidence: {
    group: 'Skills & evidence',
    definition: 'Finds demonstrated work or outcomes described in the CV, even when phrased differently.',
    configUsed: 'Work requirement statement evaluated against extracted CV evidence.',
    example: 'Work to look for: Built and maintained REST APIs in production',
  },
  qualification: {
    group: 'Credentials',
    definition: 'Checks for an accepted academic degree or field of study.',
    configUsed: 'Comma-separated accepted qualification names.',
    example: 'Accepted names: Computer Science, Software Engineering',
  },
  certification: {
    group: 'Credentials',
    definition: 'Checks for a specific professional certification listed in the CV.',
    configUsed: 'Comma-separated accepted certification names.',
    example: 'Accepted names: AWS Certified Solutions Architect',
  },
  total_work_experience: {
    group: 'Experience duration',
    definition: 'Sums non-overlapping work history across accepted work types against a minimum duration.',
    configUsed: 'Minimum months (or whole-month years) and accepted work types.',
    example: 'Minimum months: 24 (2 years) · Work types: Full-time',
  },
  role_relevant_experience: {
    group: 'Experience duration',
    definition: 'Sums work duration spent in roles matching the accepted role labels.',
    configUsed: 'Minimum months, accepted work types, and comma-separated accepted roles.',
    example: 'Minimum months: 24 · Roles: Software Engineer, Backend Developer',
  },
  industry_specific_experience: {
    group: 'Experience duration',
    definition: 'Sums work duration within the specified target industries.',
    configUsed: 'Minimum months, accepted work types, and comma-separated accepted industries.',
    example: 'Minimum months: 24 · Industries: Financial Services, FinTech',
  },
  skill_specific_experience: {
    group: 'Experience duration',
    definition: 'Sums work duration across roles where the target skill or its alternatives were applied.',
    configUsed: 'Skill name, alternative skills, minimum months, and accepted work types.',
    example: 'Skill: Python · Minimum months: 24 · Work types: Full-time',
  },
};

export type FieldError = {
  fieldId: string;
  message: string;
};

export const WORK_TYPES: { value: WorkType; label: string }[] = [
  { value: 'full_time', label: 'Full-time' },
  { value: 'part_time', label: 'Part-time' },
  { value: 'contract', label: 'Contract' },
  { value: 'freelance', label: 'Freelance' },
  { value: 'self_employed', label: 'Self-employed' },
  { value: 'internship', label: 'Internship' },
  { value: 'volunteer', label: 'Volunteer' },
  { value: 'permanent', label: 'Permanent' },
];

export const DURATION_STRATEGIES: Strategy[] = [
  'total_work_experience',
  'role_relevant_experience',
  'industry_specific_experience',
  'skill_specific_experience',
];

export const SKILL_STRATEGIES: Strategy[] = ['skill_presence', 'skill_context', 'skill_specific_experience'];

export const inputClass = 'field';

export type EditorConfig = {
  skill: string;
  alternative_skills: string;
  requirement: string;
  evidence_terms: string;
  accepted_names: string;
  minimum_months: number;
  years: string;
  accepted_work_types: WorkType[];
  accepted_roles: string;
  accepted_industries: string;
};

export type Row = {
  id: string;
  name: string;
  strategy: Strategy;
  priority: Priority;
  weight: number;
  config: EditorConfig;
  clarifications?: string[];
  sourceDescriptionRevision?: number;
};

function emptyConfig(): EditorConfig {
  return {
    skill: '',
    alternative_skills: '',
    requirement: '',
    evidence_terms: '',
    accepted_names: '',
    minimum_months: 24,
    years: '',
    accepted_work_types: ['full_time'],
    accepted_roles: '',
    accepted_industries: '',
  };
}

function durationOf(config: EditorConfig) {
  return {
    minimum_months: config.minimum_months,
    accepted_work_types: config.accepted_work_types,
    duration_policy_version: 'calendar_month_union_v1' as const,
  };
}

function alternativeSkillsOf(config: EditorConfig): string[] {
  return config.alternative_skills.split('\n').map((phrase) => phrase.trim()).filter(Boolean);
}

function fromCriterion(criterion: Criterion): Row {
  const config = emptyConfig();
  if ('skill' in criterion.evaluation_config) {
    config.skill = criterion.evaluation_config.skill;
    config.alternative_skills = criterion.evaluation_config.alternative_skills?.join('\n') ?? '';
  }
  switch (criterion.evaluation_strategy) {
    case 'skill_context':
      config.evidence_terms = criterion.evaluation_config.evidence_terms?.map((group) => group.join(', ')).join('\n') ?? '';
      break;
    case 'work_evidence':
      config.requirement = criterion.evaluation_config.requirement;
      break;
    case 'qualification':
    case 'certification':
      config.accepted_names = criterion.evaluation_config.accepted_names.join(', ');
      break;
    case 'total_work_experience':
      config.minimum_months = criterion.evaluation_config.minimum_months;
      config.accepted_work_types = [...criterion.evaluation_config.accepted_work_types];
      break;
    case 'role_relevant_experience':
      config.minimum_months = criterion.evaluation_config.minimum_months;
      config.accepted_work_types = [...criterion.evaluation_config.accepted_work_types];
      config.accepted_roles = criterion.evaluation_config.accepted_roles.join(', ');
      break;
    case 'industry_specific_experience':
      config.minimum_months = criterion.evaluation_config.minimum_months;
      config.accepted_work_types = [...criterion.evaluation_config.accepted_work_types];
      config.accepted_industries = criterion.evaluation_config.accepted_industries.join(', ');
      break;
    case 'skill_specific_experience':
      config.minimum_months = criterion.evaluation_config.minimum_months;
      config.accepted_work_types = [...criterion.evaluation_config.accepted_work_types];
      break;
  }
  return {
    id: criterion.id,
    name: criterion.name,
    strategy: criterion.evaluation_strategy,
    priority: criterion.priority,
    weight: criterion.weight,
    config,
  };
}

function toCriterion(row: Row): Criterion {
  const base = {
    id: row.id,
    name: row.name.trim(),
    priority: row.priority,
    weight: row.priority === 'optional' ? 0 : row.weight,
  };
  const names = row.config.accepted_names.split(',').map((value) => value.trim()).filter(Boolean);
  const skillConfig = { skill: row.config.skill.trim(), alternative_skills: alternativeSkillsOf(row.config) };
  switch (row.strategy) {
    case 'skill_presence':
      return { ...base, evaluation_strategy: 'skill_presence', evaluation_config: skillConfig };
    case 'skill_context':
      return {
        ...base,
        evaluation_strategy: 'skill_context',
        evaluation_config: {
          ...skillConfig,
          evidence_terms: row.config.evidence_terms.split('\n')
            .map((line) => line.split(',').map((term) => term.trim()).filter(Boolean))
            .filter((group) => group.length > 0),
        },
      };
    case 'work_evidence':
      return { ...base, evaluation_strategy: 'work_evidence', evaluation_config: { requirement: row.config.requirement.trim() } };
    case 'qualification':
      return { ...base, evaluation_strategy: 'qualification', evaluation_config: { accepted_names: names } };
    case 'certification':
      return { ...base, evaluation_strategy: 'certification', evaluation_config: { accepted_names: names } };
    case 'total_work_experience':
      return { ...base, evaluation_strategy: 'total_work_experience', evaluation_config: durationOf(row.config) };
    case 'role_relevant_experience':
      return {
        ...base,
        evaluation_strategy: 'role_relevant_experience',
        evaluation_config: {
          ...durationOf(row.config),
          accepted_roles: row.config.accepted_roles.split(',').map((value) => value.trim()).filter(Boolean),
        },
      };
    case 'industry_specific_experience':
      return {
        ...base,
        evaluation_strategy: 'industry_specific_experience',
        evaluation_config: {
          ...durationOf(row.config),
          accepted_industries: row.config.accepted_industries.split(',').map((value) => value.trim()).filter(Boolean),
        },
      };
    case 'skill_specific_experience':
      return {
        ...base,
        evaluation_strategy: 'skill_specific_experience',
        evaluation_config: { ...durationOf(row.config), ...skillConfig },
      };
  }
}

/** Whole months from a plain decimal year string; null when not exactly integral. */
export function monthsFromYears(text: string): number | null {
  const trimmed = text.trim();
  const match = /^(\d+)(?:\.(\d+))?$/.exec(trimmed);
  if (!match) return null;
  const whole = Number(match[1]);
  const fraction = match[2] ?? '';
  const numerator = fraction === '' ? 0 : Number(fraction);
  const denominator = fraction === '' ? 1 : 10 ** fraction.length;
  const scaled = numerator * 12;
  if (scaled % denominator !== 0) return null;
  return whole * 12 + scaled / denominator;
}

function newId(): string {
  const source = globalThis.crypto as (Crypto & { randomUUID?: () => string }) | undefined;
  const generator = source?.randomUUID;
  if (source && generator) return generator.call(source);
  // UUID v4 fallback for non-secure local contexts where randomUUID is absent.
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (character) => {
    const value = Math.floor(Math.random() * 16);
    return (character === 'x' ? value : (value & 0x3) | 0x8).toString(16);
  });
}

function newRow(): Row {
  return {
    id: newId(),
    name: '',
    strategy: 'skill_presence',
    priority: 'mandatory',
    weight: 100,
    config: emptyConfig(),
  };
}

export function fromProposal(proposal: ProposedCriterion, existingCount = 0): Row {
  const config = emptyConfig();
  const cfg = (proposal.evaluation_config || {}) as Record<string, unknown>;
  if (typeof cfg.skill === 'string') {
    config.skill = cfg.skill;
    config.alternative_skills = Array.isArray(cfg.alternative_skills) ? cfg.alternative_skills.join('\n') : '';
  }
  switch (proposal.evaluation_strategy) {
    case 'skill_context':
      if (Array.isArray(cfg.evidence_terms)) {
        config.evidence_terms = cfg.evidence_terms.map((group: string[]) => group.join(', ')).join('\n');
      }
      break;
    case 'work_evidence':
      config.requirement = typeof cfg.requirement === 'string' ? cfg.requirement : '';
      break;
    case 'qualification':
    case 'certification':
      config.accepted_names = Array.isArray(cfg.accepted_names)
        ? cfg.accepted_names.join(', ')
        : typeof cfg.name === 'string'
        ? cfg.name
        : '';
      break;
    case 'total_work_experience':
      config.minimum_months = typeof cfg.minimum_months === 'number' ? cfg.minimum_months : 24;
      config.accepted_work_types = Array.isArray(cfg.accepted_work_types)
        ? [...(cfg.accepted_work_types as WorkType[])]
        : ['full_time'];
      break;
    case 'role_relevant_experience':
      config.minimum_months = typeof cfg.minimum_months === 'number' ? cfg.minimum_months : 24;
      config.accepted_work_types = Array.isArray(cfg.accepted_work_types)
        ? [...(cfg.accepted_work_types as WorkType[])]
        : ['full_time'];
      config.accepted_roles = Array.isArray(cfg.accepted_roles) ? cfg.accepted_roles.join(', ') : '';
      break;
    case 'industry_specific_experience':
      config.minimum_months = typeof cfg.minimum_months === 'number' ? cfg.minimum_months : 24;
      config.accepted_work_types = Array.isArray(cfg.accepted_work_types)
        ? [...(cfg.accepted_work_types as WorkType[])]
        : ['full_time'];
      config.accepted_industries = Array.isArray(cfg.accepted_industries)
        ? cfg.accepted_industries.join(', ')
        : '';
      break;
    case 'skill_specific_experience':
      config.minimum_months = typeof cfg.minimum_months === 'number' ? cfg.minimum_months : 24;
      config.accepted_work_types = Array.isArray(cfg.accepted_work_types)
        ? [...(cfg.accepted_work_types as WorkType[])]
        : ['full_time'];
      break;
  }
  return {
    id: proposal.id || newId(),
    name: proposal.name,
    strategy: proposal.evaluation_strategy,
    priority: (proposal.priority as Priority) || 'mandatory',
    weight: proposal.priority === 'optional' ? 0 : (proposal.weight ?? (existingCount === 0 ? 100 : 0)),
    config,
    clarifications: proposal.clarifications ? [...proposal.clarifications] : [],
  };
}

export function CriteriaEditor({
  initial,
  expectedRevision,
  descriptionRevision,
  disabled,
  onSave,
  onApprove,
  saving,
  error,
  populatedProposals,
  onPopulatedProposalsConsumed,
  actionsContainer,
  hasActiveCriteria = false,
}: {
  initial: Criterion[];
  expectedRevision: number;
  descriptionRevision: number;
  disabled?: boolean;
  onSave: (criteria: Criterion[], expectedRevision: number) => Promise<void>;
  onApprove?: (criteria: Criterion[], expectedRevision: number) => Promise<void>;
  saving: boolean;
  error: string | null;
  populatedProposals?: ProposedCriterion[] | null;
  onPopulatedProposalsConsumed?: () => void;
  actionsContainer?: HTMLDivElement | null;
  hasActiveCriteria?: boolean;
}) {
  const [rows, setRows] = useState<Row[]>(() => initial.map(fromCriterion));
  const [editingState, setEditingState] = useState<{ id: string; isNew: boolean; snapshot: Row | null } | null>(null);
  const [fieldError, setFieldError] = useState<FieldError | null>(null);
  const pendingFocusIdRef = useRef<string | null>(null);
  const [guideOpen, setGuideOpen] = useState(false);
  const [prevPopulatedProposals, setPrevPopulatedProposals] = useState<ProposedCriterion[] | null | undefined>(null);
  const onConsumedRef = useRef(onPopulatedProposalsConsumed);
  useEffect(() => {
    onConsumedRef.current = onPopulatedProposalsConsumed;
  }, [onPopulatedProposalsConsumed]);

  if (populatedProposals !== prevPopulatedProposals) {
    setPrevPopulatedProposals(populatedProposals);
    if (populatedProposals && populatedProposals.length > 0) {
      const proposals = [...new Map(populatedProposals.map((proposal) => [proposal.id, proposal])).values()];
      const existingIds = new Set(rows.map((row) => row.id));
      const newRows = proposals
        .filter((proposal) => !proposal.id || !existingIds.has(proposal.id))
        .map((proposal, index) => ({
          ...fromProposal(proposal, rows.length + index),
          sourceDescriptionRevision: descriptionRevision,
        }));
      if (newRows.length > 0) {
        setRows([...rows, ...newRows]);
      }
    }
  }

  useEffect(() => {
    if (populatedProposals && populatedProposals.length > 0) {
      onConsumedRef.current?.();
    }
  }, [populatedProposals]);

  useEffect(() => {
    const focusId = pendingFocusIdRef.current;
    if (!focusId || !editingState) return;
    requestAnimationFrame(() => {
      const target = document.getElementById(focusId);
      if (target) {
        target.focus();
        pendingFocusIdRef.current = null;
      }
    });
  }, [editingState, fieldError]);

  const [localError, setLocalError] = useState<string | null>(null);
  const activeTotal = useMemo(
    () => rows.filter((r) => r.priority !== 'optional' || r.weight > 0).reduce((sum, r) => sum + r.weight, 0),
    [rows],
  );
  const isOutdatedCopy = (row: Row) =>
    row.sourceDescriptionRevision !== undefined && row.sourceDescriptionRevision !== descriptionRevision;
  const staleCopy = rows.some(isOutdatedCopy);
  const integerWeights = rows.every((row) => Number.isInteger(row.weight));
  const weightsValid = integerWeights && activeTotal === 100 && rows.every((row) => row.priority === 'optional' ? row.weight === 0 : row.weight > 0);

  const openEditModal = (row: Row) => {
    setFieldError(null);
    setEditingState({ id: row.id, isNew: false, snapshot: structuredClone(row) });
  };

  const cancelEditModal = () => {
    if (!editingState) return;
    if (editingState.isNew) {
      setRows((current) => current.filter((row) => row.id !== editingState.id));
    } else if (editingState.snapshot) {
      const saved = editingState.snapshot;
      setRows((current) => current.map((row) => (row.id === editingState.id ? saved : row)));
    }
    setFieldError(null);
    setEditingState(null);
  };

  const commitEditModal = () => {
    setFieldError(null);
    setEditingState(null);
  };

  const update = (index: number, patch: Partial<Row>) => {
    setFieldError(null);
    setRows((current) => current.map((row, position) => (position === index ? { ...row, ...patch } : row)));
  };
  const updateConfig = (index: number, patch: Partial<EditorConfig>) => {
    setFieldError(null);
    setRows((current) =>
      current.map((row, position) =>
        position === index ? { ...row, config: { ...row.config, ...patch } } : row,
      ),
    );
  };

  const failValidation = (row: Row, fieldId: string, message: string) => {
    setLocalError(message);
    setFieldError({ fieldId, message });
    pendingFocusIdRef.current = fieldId;
    setEditingState((current) =>
      current?.id === row.id ? current : { id: row.id, isNew: false, snapshot: structuredClone(row) },
    );
  };

  const submit = async (approving = false) => {
    setLocalError(null);
    setFieldError(null);
    if (staleCopy) return;

    const badYearsIndex = rows.findIndex(
      (row) => DURATION_STRATEGIES.includes(row.strategy) && row.config.years !== '' && monthsFromYears(row.config.years) === null,
    );
    if (badYearsIndex >= 0) {
      failValidation(
        rows[badYearsIndex],
        `criterion-${badYearsIndex}-years`,
        'Enter whole months directly; that year value is not exactly representable.',
      );
      return;
    }

    const badIntWeightIndex = rows.findIndex((row) => !Number.isInteger(row.weight));
    if (badIntWeightIndex >= 0) {
      failValidation(
        rows[badIntWeightIndex],
        `criterion-${badIntWeightIndex}-weight`,
        'Enter whole numbers for criterion weights.',
      );
      return;
    }

    if ((approving || rows.length > 0) && activeTotal !== 100) {
      const firstWeightedIdx = rows.findIndex((row) => row.priority !== 'optional');
      if (firstWeightedIdx >= 0) {
        failValidation(
          rows[firstWeightedIdx],
          `criterion-${firstWeightedIdx}-weight`,
          'Required and preferred weights must total exactly 100.',
        );
      } else if (rows[0]) {
        failValidation(
          rows[0],
          'criterion-0-priority',
          'Required and preferred weights must total exactly 100.',
        );
      } else {
        setLocalError('Required and preferred weights must total exactly 100.');
      }
      return;
    }

    const nonPositiveIdx = rows.findIndex((row) => (row.priority !== 'optional' || row.weight > 0) && row.weight <= 0);
    if (nonPositiveIdx >= 0) {
      failValidation(
        rows[nonPositiveIdx],
        `criterion-${nonPositiveIdx}-weight`,
        'Required and preferred criteria must have a positive weight.',
      );
      return;
    }

    const missingNameIdx = rows.findIndex((row) => !row.name.trim());
    if (missingNameIdx >= 0) {
      failValidation(rows[missingNameIdx], `criterion-${missingNameIdx}-name`, 'Every criterion needs a name.');
      return;
    }

    const missingReqIdx = rows.findIndex((row) => row.strategy === 'work_evidence' && !row.config.requirement.trim());
    if (missingReqIdx >= 0) {
      failValidation(
        rows[missingReqIdx],
        `criterion-${missingReqIdx}-requirement`,
        'Describe the work the candidate should have done.',
      );
      return;
    }

    for (let index = 0; index < rows.length; index += 1) {
      const row = rows[index];
      if (!SKILL_STRATEGIES.includes(row.strategy)) continue;
      if (!row.config.skill.trim()) {
        failValidation(row, `criterion-${index}-skill`, 'Enter a skill for each skill criterion.');
        return;
      }
      const alternatives = alternativeSkillsOf(row.config);
      if (alternatives.length > 10 || alternatives.some((phrase) => Array.from(phrase).length > 200)) {
        failValidation(
          row,
          `criterion-${index}-alternative-skills`,
          'Enter up to 10 alternative skills per criterion, each 200 characters or fewer.',
        );
        return;
      }
    }

    for (let index = 0; index < rows.length; index += 1) {
      const row = rows[index];
      if (!DURATION_STRATEGIES.includes(row.strategy)) continue;
      if (row.config.accepted_work_types.length === 0) {
        failValidation(
          row,
          `criterion-${index}-work-type-0`,
          'Duration criteria need whole months and at least one accepted work type.',
        );
        return;
      }
      if (!Number.isInteger(row.config.minimum_months)) {
        failValidation(
          row,
          `criterion-${index}-months`,
          'Duration criteria need whole months and at least one accepted work type.',
        );
        return;
      }
    }

    const action = approving ? onApprove : onSave;
    try {
      await action?.(rows.map(toCriterion), expectedRevision);
    } catch (failure) {
      setLocalError(failure instanceof Error ? failure.message : 'Saving criteria failed.');
    }
  };

  const approveAction = onApprove && (
    <Button
      type="button"
      className="order-2"
      disabled={disabled || saving || !weightsValid || staleCopy}
      onClick={() => void submit(true)}
    >
      <Check className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
      {saving ? 'Saving…' : 'Use these criteria'}
    </Button>
  );

  const editingIndex = editingState ? rows.findIndex((row) => row.id === editingState.id) : -1;
  const editingRow = editingIndex >= 0 ? rows[editingIndex] : undefined;

  return (
    <div className="grid gap-4">
      <div className="section-header mb-0">
        <h2 id="criteria-draft-title">Criteria draft</h2>
        <Button type="button" variant="outline" onClick={() => setGuideOpen(true)}>
          <Info className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
          Strategy guide
        </Button>
      </div>
      {hasActiveCriteria && <p className="feedback">The active version remains in use until a new draft is approved.</p>}
      <div className="workspace-card">
        {rows.length === 0 && <p className="workspace-section text-secondary">Add a criterion and assign weights before activating the draft.</p>}
        {rows.length > 0 && (
        <ul className="divide-y divide-border" aria-label="Criteria draft list">
          {rows.map((row, index) => {
            const strategyLabel = STRATEGIES.find((item) => item.value === row.strategy)?.label ?? row.strategy;
            const priorityLabel =
              row.priority === 'mandatory' ? 'Required' : row.priority === 'preferred' ? 'Preferred' : 'Optional';
            const displayWeight = row.priority === 'optional' ? 0 : row.weight;
            const displayName = row.name.trim() || `Criterion ${index + 1}`;

            return (
              <li key={row.id} className="p-[18px]">
                <div className="flex items-start gap-3 max-sm:flex-wrap">
                  <span className="text-secondary tabular-nums">{String(index + 1).padStart(2, '0')}</span>
                  <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                    <h3>{displayName}</h3>
                    {(row.config.requirement || row.config.skill || row.config.accepted_names || row.config.accepted_roles || row.config.accepted_industries) && (
                      <p className="metadata mt-1.5 whitespace-pre-line">{row.config.requirement || row.config.skill || row.config.accepted_names || row.config.accepted_roles || row.config.accepted_industries}</p>
                    )}
                    <p className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-secondary">
                      <span className="rounded-[3px] bg-sidebar px-1.5 py-0.5">{priorityLabel}</span>
                      <span>{strategyLabel}{row.clarifications?.length ? ' · Clarification needed' : ''}</span>
                    </p>
                  </div>
                  <strong className="shrink-0 text-[17px] tabular-nums">{displayWeight} <span className="text-[11px] text-secondary">pts</span></strong>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={disabled || saving}
                    aria-label={`Edit ${displayName}`}
                    onClick={() => openEditModal(row)}
                  >
                    <Pencil className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
        )}
        <div className={`workspace-section ${rows.length ? 'border-t border-border' : ''}`}>
          <Button type="button" variant="link" disabled={disabled || saving} onClick={() => {
            const created = newRow();
            setFieldError(null);
            setRows((current) => [...current, created]);
            setEditingState({ id: created.id, isNew: true, snapshot: null });
          }}>
            <Plus className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Add a criterion
          </Button>
        </div>
      </div>

      {staleCopy && (
        <div className="grid justify-items-start gap-2">
          <p role="alert" className="feedback feedback-error">
            The description changed after you copied suggestions.
          </p>
          <Button type="button" variant="outline" onClick={() => {
            setRows(rows.filter((row) => !isOutdatedCopy(row)));
          }}>
            Remove outdated suggestions
          </Button>
        </div>
      )}
      {(localError || error) && (
        <p role="alert" className="feedback feedback-error">{localError ?? error}</p>
      )}
      <div className="action-row">
        <Button type="button" variant="outline" disabled={disabled || saving || staleCopy} onClick={() => void submit()}>
          {saving ? 'Saving…' : 'Save criteria draft'}
        </Button>
        {actionsContainer ? createPortal(approveAction, actionsContainer) : approveAction}
        <span className="metadata tabular-nums">Draft weight total <strong>{activeTotal} / 100</strong></span>
      </div>
      {rows.length > 0 && !weightsValid && (
        <p className="text-sm text-secondary">Give each required or preferred criterion a positive weight and bring their total to 100 points.</p>
      )}

      {editingState && editingRow && (
        <WorkspaceDialog
          label={editingState.isNew ? 'Add criterion' : 'Edit criterion'}
          dismissible={!saving}
          onClose={cancelEditModal}
        >
          <WorkspaceDialogHeader
            title={editingState.isNew ? 'Add criterion' : 'Edit criterion'}
            description="Define the criterion name, priority, weight, and evaluation strategy."
            disabled={saving}
          />
          <div className="min-h-0 flex-1 overflow-y-auto px-[22px] py-5">
            <CriteriaRow
              row={editingRow}
              index={editingIndex}
              rowCount={rows.length}
              disabled={disabled}
              saving={saving}
              fieldError={fieldError}
              onUpdate={update}
              onUpdateConfig={updateConfig}
              onRemove={(idx) => {
                setRows((current) => current.filter((_, position) => position !== idx));
                setEditingState(null);
                setFieldError(null);
              }}
            />
          </div>
          <WorkspaceDialogFooter>
            <Button type="button" variant="outline" disabled={saving} onClick={cancelEditModal}>
              Cancel
            </Button>
            <Button type="button" disabled={saving} onClick={commitEditModal}>
              Done
            </Button>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
      )}

      {guideOpen && (
        <WorkspaceDialog
          label="Strategy guide"
          onClose={() => setGuideOpen(false)}
        >
          <WorkspaceDialogHeader
            title="Strategy guide"
            description="Choose the strategy that matches the CV evidence you want to assess."
            closeLabel="Close strategy guide"
          />
          <div className="flex-1 space-y-5 overflow-y-auto px-[22px] py-5">
            {(['Skills & evidence', 'Credentials', 'Experience duration'] as const).map((group) => (
              <section key={group} className="grid gap-3">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-secondary">{group}</h3>
                <ul className="divide-y divide-border border-t border-b border-border">
                  {STRATEGIES.filter((item) => STRATEGY_GUIDE[item.value].group === group).map((item) => {
                    const entry = STRATEGY_GUIDE[item.value];
                    return (
                      <li key={item.value} className="grid gap-1 py-3">
                        <strong className="text-sm font-semibold text-foreground">{item.label}</strong>
                        <p className="text-xs text-foreground">{entry.definition}</p>
                        <p className="metadata">Uses: {entry.configUsed}</p>
                        <p className="metadata">Example: {entry.example}</p>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
          </div>
          <WorkspaceDialogFooter>
            <Dialog.Close render={<Button type="button" />}>Done</Dialog.Close>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
      )}
    </div>
  );
}
