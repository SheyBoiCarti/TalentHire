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
export type RequirementKind = components['schemas']['RequirementEvidenceConfig']['kind'];
export type WorkType = NonNullable<components['schemas']['ExperienceDurationConfig']['accepted_work_types']>[number];

export const STRATEGIES: { value: Strategy; label: string }[] = [
  { value: 'skill_presence', label: 'Skill check' },
  { value: 'requirement_evidence', label: 'AI requirement check' },
  { value: 'experience_duration', label: 'Work experience duration' },
];

export const REQUIREMENT_KINDS: { value: RequirementKind; label: string; description: string }[] = [
  {
    value: 'work',
    label: 'Work & skill usage',
    description: 'Requires concrete examples of work the candidate personally performed.',
  },
  {
    value: 'credential',
    label: 'Degree or certification',
    description: 'Checks for an equivalent academic degree, license, or certification.',
  },
  {
    value: 'general',
    label: 'General or domain background',
    description: 'Checks for non-duration domain experience, authorization, or general requirements.',
  },
];

export type StrategyGuideEntry = {
  group: 'Skill check' | 'AI requirement check' | 'Experience duration';
  definition: string;
  configUsed: string;
  example: string;
};

export const STRATEGY_GUIDE: Record<Strategy, StrategyGuideEntry> = {
  skill_presence: {
    group: 'Skill check',
    definition: 'Deterministic check for whether a discrete tool, language, or one of its alternatives appears in the CV.',
    configUsed: 'Skill name and optional alternative skills.',
    example: 'Skill: SQL · Alternatives: PostgreSQL, MySQL',
  },
  requirement_evidence: {
    group: 'AI requirement check',
    definition: 'Uses embeddings and AI reasoning with verified CV quotes to assess demonstrated work, contextual skill use, degrees, certifications, or domain background.',
    configUsed: 'Requirement statement and requirement type (work, credential, or general).',
    example: 'Work: Built and maintained production REST APIs · Credential: Bachelor’s degree in Computer Science',
  },
  experience_duration: {
    group: 'Experience duration',
    definition: 'Sums non-overlapping dated employment months against a minimum threshold, optionally filtered by an AI-matched scope description.',
    configUsed: 'Minimum months (or whole-month years), optional scope description, and optional work-type filter.',
    example: 'Minimum months: 24 · Scope: Backend software engineering (or leave blank for all employment)',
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

export const inputClass = 'field';

export type EditorConfig = {
  skill: string;
  alternative_skills: string;
  requirement: string;
  kind: RequirementKind;
  minimum_months: number;
  years: string;
  scope_description: string;
  accepted_work_types: WorkType[];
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
    kind: 'work',
    minimum_months: 24,
    years: '',
    scope_description: '',
    accepted_work_types: [],
  };
}

function alternativeSkillsOf(config: EditorConfig): string[] {
  return config.alternative_skills.split('\n').map((phrase) => phrase.trim()).filter(Boolean);
}

function fromCriterion(criterion: Criterion): Row {
  const config = emptyConfig();
  switch (criterion.evaluation_strategy) {
    case 'skill_presence':
      config.skill = criterion.evaluation_config.skill;
      config.alternative_skills = criterion.evaluation_config.alternative_skills?.join('\n') ?? '';
      break;
    case 'requirement_evidence':
      config.requirement = criterion.evaluation_config.requirement;
      config.kind = criterion.evaluation_config.kind ?? 'work';
      break;
    case 'experience_duration':
      config.minimum_months = criterion.evaluation_config.minimum_months;
      config.scope_description = criterion.evaluation_config.scope_description ?? '';
      config.accepted_work_types = [...(criterion.evaluation_config.accepted_work_types ?? [])];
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
  switch (row.strategy) {
    case 'skill_presence':
      return {
        ...base,
        evaluation_strategy: 'skill_presence',
        evaluation_config: {
          skill: row.config.skill.trim(),
          alternative_skills: alternativeSkillsOf(row.config),
        },
      };
    case 'requirement_evidence':
      return {
        ...base,
        evaluation_strategy: 'requirement_evidence',
        evaluation_config: {
          requirement: row.config.requirement.trim(),
          kind: row.config.kind,
        },
      };
    case 'experience_duration':
      return {
        ...base,
        evaluation_strategy: 'experience_duration',
        evaluation_config: {
          minimum_months: row.config.minimum_months,
          scope_description: row.config.scope_description.trim(),
          accepted_work_types: row.config.accepted_work_types,
          duration_policy_version: 'calendar_month_union_v1',
        },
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
      config.skill = typeof cfg.skill === 'string' ? cfg.skill : '';
      config.alternative_skills = Array.isArray(cfg.alternative_skills)
        ? cfg.alternative_skills.join('\n')
        : '';
      break;
    case 'requirement_evidence':
      config.requirement = typeof cfg.requirement === 'string' ? cfg.requirement : '';
      config.kind =
        cfg.kind === 'work' || cfg.kind === 'credential' || cfg.kind === 'general'
          ? cfg.kind
          : 'work';
      break;
    case 'experience_duration':
      config.minimum_months = typeof cfg.minimum_months === 'number' ? cfg.minimum_months : 24;
      config.scope_description = typeof cfg.scope_description === 'string' ? cfg.scope_description : '';
      config.accepted_work_types = Array.isArray(cfg.accepted_work_types)
        ? [...(cfg.accepted_work_types as WorkType[])]
        : [];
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

function rowSummary(row: Row): string {
  switch (row.strategy) {
    case 'skill_presence':
      return [row.config.skill, ...alternativeSkillsOf(row.config)].filter(Boolean).join(' or ');
    case 'requirement_evidence':
      return row.config.requirement;
    case 'experience_duration': {
      const scope = row.config.scope_description.trim();
      return scope ? `${row.config.minimum_months} months · ${scope}` : `${row.config.minimum_months} months · All employment`;
    }
  }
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
  const committedRows = useMemo(
    () => (editingState?.isNew ? rows.filter((r) => r.id !== editingState.id) : rows),
    [editingState, rows],
  );
  const activeTotal = useMemo(
    () => committedRows.filter((r) => r.priority !== 'optional' || r.weight > 0).reduce((sum, r) => sum + r.weight, 0),
    [committedRows],
  );
  const isOutdatedCopy = (row: Row) =>
    row.sourceDescriptionRevision !== undefined && row.sourceDescriptionRevision !== descriptionRevision;
  const staleCopy = rows.some(isOutdatedCopy);
  const integerWeights = committedRows.every((row) => Number.isInteger(row.weight));
  const weightsValid = integerWeights && activeTotal === 100 && committedRows.every((row) => row.priority === 'optional' ? row.weight === 0 : row.weight > 0);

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
      (row) => row.strategy === 'experience_duration' && row.config.years !== '' && monthsFromYears(row.config.years) === null,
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

    const missingReqIdx = rows.findIndex((row) => row.strategy === 'requirement_evidence' && !row.config.requirement.trim());
    if (missingReqIdx >= 0) {
      failValidation(
        rows[missingReqIdx],
        `criterion-${missingReqIdx}-requirement`,
        'Describe the requirement the candidate should demonstrate.',
      );
      return;
    }

    for (let index = 0; index < rows.length; index += 1) {
      const row = rows[index];
      if (row.strategy !== 'skill_presence') continue;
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
      if (row.strategy !== 'experience_duration') continue;
      if (!Number.isInteger(row.config.minimum_months) || row.config.minimum_months < 0) {
        failValidation(
          row,
          `criterion-${index}-months`,
          'Duration criteria need whole months (0 or more).',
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
        {committedRows.length === 0 && <p className="workspace-section text-secondary">Add a criterion and assign weights before activating the draft.</p>}
        {committedRows.length > 0 && (
        <ul className="divide-y divide-border" aria-label="Criteria draft list">
          {committedRows.map((row, index) => {
            const strategyLabel = STRATEGIES.find((item) => item.value === row.strategy)?.label ?? row.strategy;
            const priorityLabel =
              row.priority === 'mandatory' ? 'Required' : row.priority === 'preferred' ? 'Preferred' : 'Optional';
            const displayWeight = row.priority === 'optional' ? 0 : row.weight;
            const displayName = row.name.trim() || `Criterion ${index + 1}`;
            const summary = rowSummary(row);

            return (
              <li key={row.id} className="p-[18px]">
                <div className="flex items-start gap-3 max-sm:flex-wrap">
                  <span className="text-secondary tabular-nums">{String(index + 1).padStart(2, '0')}</span>
                  <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                    <h3>{displayName}</h3>
                    {summary && (
                      <p className="metadata mt-1.5 whitespace-pre-line">{summary}</p>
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
      {committedRows.length > 0 && !weightsValid && (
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
            description="Choose one of three strategies that matches the CV evidence you want to assess."
            closeLabel="Close strategy guide"
          />
          <div className="flex-1 space-y-5 overflow-y-auto px-[22px] py-5">
            <ul className="divide-y divide-border border-t border-b border-border">
              {STRATEGIES.map((item) => {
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
          </div>
          <WorkspaceDialogFooter>
            <Dialog.Close render={<Button type="button" />}>Done</Dialog.Close>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
      )}
    </div>
  );
}
