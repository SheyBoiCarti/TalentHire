'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { CriteriaRow } from '@/components/criteria-row';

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

export const inputClass = 'w-full rounded-md border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-border';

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
}) {
  const [rows, setRows] = useState<Row[]>(() => initial.map(fromCriterion));
  const appliedProposalsRef = useRef<ProposedCriterion[] | null>(null);
  const onConsumedRef = useRef(onPopulatedProposalsConsumed);
  useEffect(() => {
    onConsumedRef.current = onPopulatedProposalsConsumed;
  }, [onPopulatedProposalsConsumed]);

  // Synchronize incoming proposals inside a useEffect hook to prevent state mutation during render (ISSUE-026)
  useEffect(() => {
    if (populatedProposals && populatedProposals !== appliedProposalsRef.current) {
      appliedProposalsRef.current = populatedProposals;
      setRows((prev) => {
        const proposals = [...new Map(populatedProposals.map((proposal) => [proposal.id, proposal])).values()];
        const newRows = proposals.filter((proposal) => !prev.some((row) => row.id === proposal.id)).map((proposal, index) => ({
          ...fromProposal(proposal, prev.length + index),
          sourceDescriptionRevision: descriptionRevision,
        }));
        return [...prev, ...newRows];
      });
      if (populatedProposals.length > 0) {
        onConsumedRef.current?.();
      }
    } else if (!populatedProposals) {
      appliedProposalsRef.current = null;
    }
  }, [populatedProposals, descriptionRevision]);

  const [localError, setLocalError] = useState<string | null>(null);
  const activeTotal = useMemo(
    () => rows.filter((r) => r.priority !== 'optional' || r.weight > 0).reduce((sum, r) => sum + r.weight, 0),
    [rows],
  );
  const isOutdatedCopy = (row: Row) =>
    row.sourceDescriptionRevision !== undefined && row.sourceDescriptionRevision !== descriptionRevision;
  const staleCopy = rows.some(isOutdatedCopy);
  const invalidYears = rows.some(
    (row) => DURATION_STRATEGIES.includes(row.strategy) && row.config.years !== '' && monthsFromYears(row.config.years) === null,
  );
  const integerWeights = rows.every((row) => Number.isInteger(row.weight));
  const weightsValid = integerWeights && activeTotal === 100 && rows.every((row) => row.priority === 'optional' ? row.weight === 0 : row.weight > 0);

  const update = (index: number, patch: Partial<Row>) => {
    setRows((current) => current.map((row, position) => (position === index ? { ...row, ...patch } : row)));
  };
  const updateConfig = (index: number, patch: Partial<EditorConfig>) => {
    setRows((current) =>
      current.map((row, position) =>
        position === index ? { ...row, config: { ...row.config, ...patch } } : row,
      ),
    );
  };

  const submit = async (approving = false) => {
    setLocalError(null);
    if (invalidYears || staleCopy) return;
    if (!integerWeights) {
      setLocalError('Enter whole numbers for criterion weights.');
      return;
    }
    if ((approving || rows.length > 0) && activeTotal !== 100) {
      setLocalError('Required and preferred weights must total exactly 100.');
      return;
    }
    if (rows.some((row) => (row.priority !== 'optional' || row.weight > 0) && row.weight <= 0)) {
      setLocalError('Required and preferred criteria must have a positive weight.');
      return;
    }
    if (rows.some((row) => !row.name.trim())) {
      setLocalError('Every criterion needs a name.');
      return;
    }
    if (rows.some((row) => row.strategy === 'work_evidence' && !row.config.requirement.trim())) {
      setLocalError('Describe the work the candidate should have done.');
      return;
    }
    for (const row of rows) {
      if (!SKILL_STRATEGIES.includes(row.strategy)) continue;
      if (!row.config.skill.trim()) {
        setLocalError('Enter a skill for each skill criterion.');
        return;
      }
      const alternatives = alternativeSkillsOf(row.config);
      if (alternatives.length > 10 || alternatives.some((phrase) => Array.from(phrase).length > 200)) {
        setLocalError('Enter up to 10 alternative skills per criterion, each 200 characters or fewer.');
        return;
      }
    }
    if (
      rows.some(
        (row) =>
          DURATION_STRATEGIES.includes(row.strategy) &&
          (row.config.accepted_work_types.length === 0 || !Number.isInteger(row.config.minimum_months)),
      )
    ) {
      setLocalError('Duration criteria need whole months and at least one accepted work type.');
      return;
    }
    const action = approving ? onApprove : onSave;
    try {
      await action?.(rows.map(toCriterion), expectedRevision);
    } catch (failure) {
      setLocalError(failure instanceof Error ? failure.message : 'Saving criteria failed.');
    }
  };

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="metadata tabular-nums">
          Active weight total <strong>{activeTotal} / 100</strong>
        </span>
        <Button type="button" variant="outline" disabled={disabled || saving} onClick={() => setRows((current) => [...current, newRow()])}>
          Add a criterion
        </Button>
      </div>
      {rows.length === 0 && <p className="text-secondary">Add a criterion and assign weights before activating the draft.</p>}
      {rows.map((row, index) => (
        <CriteriaRow
          key={row.id}
          row={row}
          index={index}
          rowCount={rows.length}
          disabled={disabled}
          saving={saving}
          onUpdate={update}
          onUpdateConfig={updateConfig}
          onRemove={(idx) => setRows((current) => current.filter((_, position) => position !== idx))}
        />
      ))}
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
        <Button type="button" variant="outline" disabled={disabled || saving || invalidYears || staleCopy} onClick={() => void submit()}>
          {saving ? 'Saving…' : 'Save criteria draft'}
        </Button>
        {onApprove && (
          <Button
            type="button"
            disabled={disabled || saving || !weightsValid || invalidYears || staleCopy}
            onClick={() => void submit(true)}
          >
            {saving ? 'Saving…' : 'Use these criteria'}
          </Button>
        )}
      </div>
      {rows.length > 0 && !weightsValid && (
        <p className="text-sm text-secondary">Give each required or preferred criterion a positive weight and bring their total to 100 points.</p>
      )}
    </div>
  );
}
