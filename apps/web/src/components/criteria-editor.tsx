'use client';
import { useEffect, useMemo, useState } from 'react';
import type { components } from '../../../../packages/api-types';
import { Button } from '@/components/ui/button';

type Criterion = components['schemas']['CriteriaRead']['criteria'][number];
type ProposedCriterion = components['schemas']['ProposedCriterion'];
type Strategy = Criterion['evaluation_strategy'];
type Priority = Criterion['priority'];
type WorkType = components['schemas']['DurationConfig']['accepted_work_types'][number];

const STRATEGIES: { value: Strategy; label: string }[] = [
  { value: 'skill_presence', label: 'Skill presence' },
  { value: 'skill_context', label: 'Skill in context' },
  { value: 'qualification', label: 'Qualification' },
  { value: 'certification', label: 'Certification' },
  { value: 'total_work_experience', label: 'Total work experience' },
  { value: 'role_relevant_experience', label: 'Role-relevant experience' },
  { value: 'industry_specific_experience', label: 'Industry-specific experience' },
  { value: 'skill_specific_experience', label: 'Skill-specific experience' },
];

const WORK_TYPES: { value: WorkType; label: string }[] = [
  { value: 'full_time', label: 'Full-time' },
  { value: 'part_time', label: 'Part-time' },
  { value: 'contract', label: 'Contract' },
  { value: 'freelance', label: 'Freelance' },
  { value: 'self_employed', label: 'Self-employed' },
  { value: 'internship', label: 'Internship' },
  { value: 'volunteer', label: 'Volunteer' },
];

const DURATION_STRATEGIES: Strategy[] = [
  'total_work_experience',
  'role_relevant_experience',
  'industry_specific_experience',
  'skill_specific_experience',
];

const inputClass = 'w-full rounded-md border border-[#dce2d9] bg-white px-3 py-2 text-sm outline-none focus:border-[#53816e]';

type EditorConfig = {
  skill: string;
  accepted_names: string;
  minimum_months: number;
  years: string;
  accepted_work_types: WorkType[];
  accepted_roles: string;
  accepted_industries: string;
};

type Row = {
  id: string;
  name: string;
  strategy: Strategy;
  priority: Priority;
  weight: number;
  config: EditorConfig;
  clarifications?: string[];
};

function emptyConfig(): EditorConfig {
  return {
    skill: '',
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

function fromCriterion(criterion: Criterion): Row {
  const config = emptyConfig();
  switch (criterion.evaluation_strategy) {
    case 'skill_presence':
    case 'skill_context':
      config.skill = criterion.evaluation_config.skill;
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
      config.skill = criterion.evaluation_config.skill;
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
  const base = { id: row.id, name: row.name.trim(), priority: row.priority, weight: row.weight };
  const names = row.config.accepted_names.split(',').map((value) => value.trim()).filter(Boolean);
  switch (row.strategy) {
    case 'skill_presence':
      return { ...base, evaluation_strategy: 'skill_presence', evaluation_config: { skill: row.config.skill.trim() } };
    case 'skill_context':
      return { ...base, evaluation_strategy: 'skill_context', evaluation_config: { skill: row.config.skill.trim() } };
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
        evaluation_config: { ...durationOf(row.config), skill: row.config.skill.trim() },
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
  switch (proposal.evaluation_strategy) {
    case 'skill_presence':
    case 'skill_context':
      config.skill = typeof cfg.skill === 'string' ? cfg.skill : '';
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
      config.skill = typeof cfg.skill === 'string' ? cfg.skill : '';
      break;
  }
  return {
    id: proposal.id || newId(),
    name: proposal.name,
    strategy: proposal.evaluation_strategy,
    priority: (proposal.priority as Priority) || 'mandatory',
    weight: proposal.weight ?? (existingCount === 0 ? 100 : 0),
    config,
    clarifications: proposal.clarifications ? [...proposal.clarifications] : [],
  };
}

export function CriteriaEditor({
  initial,
  expectedRevision,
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
  disabled?: boolean;
  onSave: (criteria: Criterion[], expectedRevision: number) => Promise<void>;
  onApprove?: (criteria: Criterion[], expectedRevision: number) => Promise<void>;
  saving: boolean;
  error: string | null;
  populatedProposals?: ProposedCriterion[] | null;
  onPopulatedProposalsConsumed?: () => void;
}) {
  const [rows, setRows] = useState<Row[]>(() => (initial.length ? initial.map(fromCriterion) : [newRow()]));
  const [appliedProposals, setAppliedProposals] = useState<ProposedCriterion[] | null>(null);

  // Copying suggestions is an explicit recruiter action from the sibling panel.
  // Adjust rows during render (React's prop-change pattern) instead of in an effect,
  // so the copied proposals appear in the same commit as the click.
  if (populatedProposals && populatedProposals !== appliedProposals) {
    setAppliedProposals(populatedProposals);
    setRows((prev) => {
      const isBlank = prev.length === 1 && !prev[0].name.trim() && !prev[0].config.skill.trim();
      const newRows = populatedProposals.map((p, idx) =>
        fromProposal(p, isBlank ? idx : prev.length + idx),
      );
      return isBlank ? newRows : [...prev, ...newRows];
    });
  } else if (!populatedProposals && appliedProposals !== null) {
    setAppliedProposals(null);
  }

  useEffect(() => {
    if (populatedProposals && populatedProposals.length > 0) {
      onPopulatedProposalsConsumed?.();
    }
  }, [populatedProposals, onPopulatedProposalsConsumed]);
  const [localError, setLocalError] = useState<string | null>(null);
  const activeTotal = useMemo(
    () => rows.filter((row) => row.priority !== 'optional').reduce((sum, row) => sum + row.weight, 0),
    [rows],
  );
  const overlapping = useMemo(() => {
    const seen = new Map<string, number>();
    for (const row of rows) {
      const skill = row.config.skill.trim().toLowerCase();
      if (!skill) continue;
      seen.set(skill, (seen.get(skill) ?? 0) + 1);
    }
    return [...seen.entries()].filter(([, count]) => count > 1).map(([skill]) => skill);
  }, [rows]);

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

  const submit = async () => {
    setLocalError(null);
    if (activeTotal !== 100) {
      setLocalError('Active (mandatory and preferred) weights must total exactly 100.');
      return;
    }
    if (rows.some((row) => !row.name.trim())) {
      setLocalError('Every criterion needs a name.');
      return;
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
    try {
      await onSave(rows.map(toCriterion), expectedRevision);
    } catch (failure) {
      setLocalError(failure instanceof Error ? failure.message : 'Saving the criteria draft failed.');
    }
  };

  const submitApprove = async () => {
    setLocalError(null);
    if (activeTotal !== 100) {
      setLocalError('Active (mandatory and preferred) weights must total exactly 100.');
      return;
    }
    if (overlapping.length > 0) {
      setLocalError(`Duplicate skills detected: ${overlapping.join(', ')}. Combine them into one criterion.`);
      return;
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
    try {
      if (onApprove) {
        await onApprove(rows.map(toCriterion), expectedRevision);
      }
    } catch (failure) {
      setLocalError(failure instanceof Error ? failure.message : 'Approving criteria failed.');
    }
  };

  return (
    <div className="grid gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="connection-label">
          ACTIVE WEIGHT TOTAL: <strong>{activeTotal} / 100</strong>
        </span>
        <Button type="button" variant="outline" disabled={disabled || saving} onClick={() => setRows((current) => [...current, newRow()])}>
          Add criterion
        </Button>
      </div>
      {overlapping.length > 0 && (
        <p role="alert" className="text-sm text-[#9e6b2f]">
          Overlapping skill criteria: {overlapping.join(', ')}. Both remain independent; nothing is deduplicated.
        </p>
      )}
      {rows.map((row, index) => {
        const prefix = `Criterion ${index + 1}`;
        const duration = DURATION_STRATEGIES.includes(row.strategy);
        return (
          <fieldset key={row.id} className="grid gap-3 rounded-md border border-[#e4e9df] p-4">
            <legend className="px-1 text-xs font-semibold text-[#6e7f71]">{prefix}</legend>
            {row.clarifications && row.clarifications.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 rounded-md bg-[#fff8e6] p-2 text-xs text-[#8a6100]">
                <span className="font-semibold">Clarification required:</span>
                {row.clarifications.map((flag, fi) => (
                  <span key={fi} className="rounded bg-[#ffeaa7] px-2 py-0.5 font-medium">
                    {flag}
                  </span>
                ))}
              </div>
            )}
            <div className="grid gap-3 md:grid-cols-2">
              <div className="grid gap-1">
                <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-name`}>{prefix} name</label>
                <input id={`criterion-${index}-name`} className={inputClass} value={row.name} maxLength={200} onChange={(event) => update(index, { name: event.target.value })} />
              </div>
              <div className="grid gap-1">
                <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-strategy`}>{prefix} strategy</label>
                <select id={`criterion-${index}-strategy`} className={inputClass} value={row.strategy} onChange={(event) => update(index, { strategy: event.target.value as Strategy })}>
                  {STRATEGIES.map((strategy) => <option key={strategy.value} value={strategy.value}>{strategy.label}</option>)}
                </select>
              </div>
            </div>
            <div className="grid gap-3 md:grid-cols-3">
              <div className="grid gap-1">
                <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-priority`}>{prefix} priority</label>
                <select id={`criterion-${index}-priority`} className={inputClass} value={row.priority} onChange={(event) => update(index, { priority: event.target.value as Priority, weight: event.target.value === 'optional' ? 0 : row.weight })}>
                  <option value="mandatory">Mandatory</option>
                  <option value="preferred">Preferred</option>
                  <option value="optional">Optional (weight 0)</option>
                </select>
              </div>
              <div className="grid gap-1">
                <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-weight`}>
                  {rows.length === 1 ? 'Weight' : `${prefix} weight`}
                </label>
                <input
                  id={`criterion-${index}-weight`}
                  aria-label={rows.length === 1 ? 'Weight' : `${prefix} weight`}
                  className={inputClass}
                  type="number"
                  min={0}
                  max={100}
                  step={1}
                  value={row.weight}
                  disabled={row.priority === 'optional'}
                  onChange={(event) => update(index, { weight: Number(event.target.value) })}
                />
              </div>
              <div className="flex items-end">
                <Button type="button" variant="outline" disabled={disabled || saving || rows.length === 1} onClick={() => setRows((current) => current.filter((_, position) => position !== index))}>
                  Remove {prefix.toLowerCase()}
                </Button>
              </div>
            </div>
            {(row.strategy === 'skill_presence' || row.strategy === 'skill_context' || row.strategy === 'skill_specific_experience') && (
              <div className="grid gap-1">
                <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-skill`}>{prefix} skill</label>
                <input id={`criterion-${index}-skill`} className={inputClass} value={row.config.skill} maxLength={200} placeholder="e.g. SQL" onChange={(event) => updateConfig(index, { skill: event.target.value })} />
              </div>
            )}
            {(row.strategy === 'qualification' || row.strategy === 'certification') && (
              <div className="grid gap-1">
                <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-names`}>{prefix} accepted names</label>
                <input id={`criterion-${index}-names`} className={inputClass} value={row.config.accepted_names} placeholder="Comma-separated exact names" onChange={(event) => updateConfig(index, { accepted_names: event.target.value })} />
              </div>
            )}
            {duration && (
              <>
                <div className="grid gap-3 md:grid-cols-2">
                  <div className="grid gap-1">
                    <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-months`}>{prefix} minimum months</label>
                    <input id={`criterion-${index}-months`} className={inputClass} type="number" min={0} max={1200} step={1} value={row.config.minimum_months} onChange={(event) => updateConfig(index, { minimum_months: Number(event.target.value) })} />
                  </div>
                  <div className="grid gap-1">
                    <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-years`}>{prefix} years (optional)</label>
                    <input
                      id={`criterion-${index}-years`}
                      className={inputClass}
                      inputMode="decimal"
                      value={row.config.years}
                      placeholder="e.g. 2.5 → 30 months"
                      onChange={(event) => {
                        const text = event.target.value;
                        const months = monthsFromYears(text);
                        if (text === '') {
                          updateConfig(index, { years: '' });
                        } else if (months === null) {
                          updateConfig(index, { years: text });
                        } else {
                          updateConfig(index, { years: text, minimum_months: months });
                        }
                      }}
                    />
                    {row.config.years !== '' && monthsFromYears(row.config.years) === null && (
                      <p role="alert" className="text-xs text-[#9e4b3e]">Enter whole months directly; that year value is not exactly representable.</p>
                    )}
                  </div>
                </div>
                <div className="grid gap-1">
                  <span className="text-xs font-semibold text-[#6e7f71]">{prefix} accepted work types</span>
                  <div className="flex flex-wrap gap-3 text-sm">
                    {WORK_TYPES.map((type) => (
                      <label key={type.value} className="flex items-center gap-1">
                        <input
                          type="checkbox"
                          checked={row.config.accepted_work_types.includes(type.value)}
                          onChange={(event) =>
                            updateConfig(index, {
                              accepted_work_types: event.target.checked
                                ? [...row.config.accepted_work_types, type.value]
                                : row.config.accepted_work_types.filter((value) => value !== type.value),
                            })
                          }
                        />
                        {type.label}
                      </label>
                    ))}
                  </div>
                </div>
                {row.strategy === 'role_relevant_experience' && (
                  <div className="grid gap-1">
                    <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-roles`}>{prefix} accepted roles</label>
                    <input id={`criterion-${index}-roles`} className={inputClass} value={row.config.accepted_roles} placeholder="Comma-separated roles" onChange={(event) => updateConfig(index, { accepted_roles: event.target.value })} />
                  </div>
                )}
                {row.strategy === 'industry_specific_experience' && (
                  <div className="grid gap-1">
                    <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`criterion-${index}-industries`}>{prefix} accepted industries</label>
                    <input id={`criterion-${index}-industries`} className={inputClass} value={row.config.accepted_industries} placeholder="Comma-separated industries" onChange={(event) => updateConfig(index, { accepted_industries: event.target.value })} />
                  </div>
                )}
              </>
            )}
          </fieldset>
        );
      })}
      {(localError || error) && (
        <p role="alert" className="text-sm text-[#9e4b3e]">{localError ?? error}</p>
      )}
      <div className="flex flex-wrap gap-3">
        <Button type="button" disabled={disabled || saving} onClick={() => void submit()}>
          {saving ? 'Saving…' : 'Save criteria draft'}
        </Button>
        {onApprove && (
          <Button
            type="button"
            disabled={disabled || saving || activeTotal !== 100}
            onClick={() => void submitApprove()}
          >
            {saving ? 'Approving…' : 'Approve criteria'}
          </Button>
        )}
      </div>
      {rows.length > 0 && activeTotal !== 100 && (
        <p className="text-xs text-[#68746a]">Active weights must total 100 before the draft can be saved or approved.</p>
      )}
    </div>
  );
}
