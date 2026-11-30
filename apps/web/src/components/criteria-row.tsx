'use client';

import { Info } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  type Row,
  type EditorConfig,
  type Strategy,
  type Priority,
  type RequirementKind,
  type FieldError,
  STRATEGIES,
  REQUIREMENT_KINDS,
  WORK_TYPES,
  inputClass,
  monthsFromYears,
} from './criteria-editor';

export interface CriteriaRowProps {
  row: Row;
  index: number;
  rowCount: number;
  disabled?: boolean;
  saving?: boolean;
  fieldError?: FieldError | null;
  onUpdate: (index: number, patch: Partial<Row>) => void;
  onUpdateConfig: (index: number, patch: Partial<EditorConfig>) => void;
  onRemove: (index: number) => void;
}

/**
 * Modular component for editing a single criterion within CriteriaEditor.
 */
export function CriteriaRow({
  row,
  index,
  rowCount,
  disabled = false,
  saving = false,
  fieldError = null,
  onUpdate,
  onUpdateConfig,
  onRemove,
}: CriteriaRowProps) {
  const prefix = `Criterion ${index + 1}`;
  const duration = row.strategy === 'experience_duration';
  const yearsInvalid = row.config.years !== '' && monthsFromYears(row.config.years) === null;
  const selectedKind = REQUIREMENT_KINDS.find((item) => item.value === row.config.kind) ?? REQUIREMENT_KINDS[0];

  const errorFor = (fieldId: string) => (fieldError?.fieldId === fieldId ? fieldError.message : null);

  return (
    <fieldset disabled={disabled || saving} className="grid min-w-0 gap-3 border-t border-border pt-3 pb-1">
      <legend className="sr-only">{prefix}</legend>
      {row.clarifications && row.clarifications.length > 0 && (
        <div className="flex flex-wrap items-start gap-2 border-l-2 border-control bg-muted px-3 py-2 text-xs text-foreground">
          <Info className="mt-0.5 size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
          <span className="text-secondary">
            <strong className="font-semibold text-foreground">Clarification required:</strong>{' '}
            {row.clarifications.join(' · ')}
          </span>
        </div>
      )}
      <div className="grid gap-3 md:grid-cols-[minmax(0,2fr)_minmax(0,1.25fr)_minmax(72px,0.75fr)]">
        <div className="grid gap-1">
          <label className="field-label" htmlFor={`criterion-${index}-name`}>
            {prefix} name
          </label>
          <input
            id={`criterion-${index}-name`}
            className={inputClass}
            value={row.name}
            maxLength={200}
            aria-invalid={errorFor(`criterion-${index}-name`) ? true : undefined}
            aria-describedby={errorFor(`criterion-${index}-name`) ? `criterion-${index}-name-error` : undefined}
            onChange={(event) => onUpdate(index, { name: event.target.value })}
          />
          {errorFor(`criterion-${index}-name`) && (
            <p id={`criterion-${index}-name-error`} role="alert" className="text-xs text-danger">
              {errorFor(`criterion-${index}-name`)}
            </p>
          )}
        </div>
        <div className="grid gap-1">
          <label className="field-label" htmlFor={`criterion-${index}-priority`}>
            {prefix} priority
          </label>
          <select
            id={`criterion-${index}-priority`}
            className={inputClass}
            value={row.priority}
            aria-invalid={errorFor(`criterion-${index}-priority`) ? true : undefined}
            aria-describedby={errorFor(`criterion-${index}-priority`) ? `criterion-${index}-priority-error` : undefined}
            onChange={(event) =>
              onUpdate(index, {
                priority: event.target.value as Priority,
                weight: event.target.value === 'optional' ? 0 : row.weight,
              })
            }
          >
            <option value="mandatory">Required</option>
            <option value="preferred">Preferred</option>
            <option value="optional">Optional (weight 0)</option>
          </select>
          {errorFor(`criterion-${index}-priority`) && (
            <p id={`criterion-${index}-priority-error`} role="alert" className="text-xs text-danger">
              {errorFor(`criterion-${index}-priority`)}
            </p>
          )}
        </div>
        <div className="grid gap-1">
          <label className="field-label" htmlFor={`criterion-${index}-weight`}>
            {rowCount === 1 ? 'Weight' : `${prefix} weight`}
          </label>
          <input
            id={`criterion-${index}-weight`}
            aria-label={rowCount === 1 ? 'Weight' : `${prefix} weight`}
            className={`${inputClass} tabular-nums`}
            type="number"
            min={0}
            max={100}
            step={1}
            value={row.weight}
            disabled={row.priority === 'optional'}
            aria-invalid={errorFor(`criterion-${index}-weight`) ? true : undefined}
            aria-describedby={errorFor(`criterion-${index}-weight`) ? `criterion-${index}-weight-error` : undefined}
            onChange={(event) => onUpdate(index, { weight: Number(event.target.value) })}
          />
          {errorFor(`criterion-${index}-weight`) && (
            <p id={`criterion-${index}-weight-error`} role="alert" className="text-xs text-danger">
              {errorFor(`criterion-${index}-weight`)}
            </p>
          )}
        </div>
      </div>
      <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_auto]">
        <div className="grid gap-1">
          <label className="field-label" htmlFor={`criterion-${index}-strategy`}>
            {prefix} strategy
          </label>
          <select
            id={`criterion-${index}-strategy`}
            className={inputClass}
            value={row.strategy}
            onChange={(event) => onUpdate(index, { strategy: event.target.value as Strategy })}
          >
            {STRATEGIES.map((strategy) => (
              <option key={strategy.value} value={strategy.value}>
                {strategy.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex items-end">
          <Button
            type="button"
            variant="outline"
            disabled={disabled || saving}
            onClick={() => onRemove(index)}
          >
            Remove {prefix.toLowerCase()}
          </Button>
        </div>
      </div>
      {row.strategy === 'requirement_evidence' && (
        <div className="grid gap-3">
          <div className="grid gap-1">
            <label className="field-label" htmlFor={`criterion-${index}-kind`}>
              Requirement type
            </label>
            <select
              id={`criterion-${index}-kind`}
              className={inputClass}
              value={row.config.kind}
              aria-describedby={`criterion-${index}-kind-help`}
              onChange={(event) => onUpdateConfig(index, { kind: event.target.value as RequirementKind })}
            >
              {REQUIREMENT_KINDS.map((kind) => (
                <option key={kind.value} value={kind.value}>
                  {kind.label}
                </option>
              ))}
            </select>
            <p id={`criterion-${index}-kind-help`} className="text-xs text-secondary">
              {selectedKind.description}
            </p>
          </div>
          <div className="grid gap-1">
            <label className="field-label" htmlFor={`criterion-${index}-requirement`}>
              Requirement to look for
            </label>
            <textarea
              id={`criterion-${index}-requirement`}
              className={inputClass}
              rows={2}
              maxLength={21000}
              aria-invalid={errorFor(`criterion-${index}-requirement`) ? true : undefined}
              aria-describedby={
                errorFor(`criterion-${index}-requirement`)
                  ? `criterion-${index}-requirement-error criterion-${index}-requirement-help`
                  : `criterion-${index}-requirement-help`
              }
              value={row.config.requirement}
              placeholder={
                row.config.kind === 'credential'
                  ? "e.g. Bachelor's degree in Computer Science or related field"
                  : row.config.kind === 'general'
                  ? 'e.g. Experience in regulated healthcare environments'
                  : 'e.g. Built or maintained backend APIs in Python'
              }
              onChange={(event) => onUpdateConfig(index, { requirement: event.target.value })}
            />
            {errorFor(`criterion-${index}-requirement`) && (
              <p id={`criterion-${index}-requirement-error`} role="alert" className="text-xs text-danger">
                {errorFor(`criterion-${index}-requirement`)}
              </p>
            )}
            <p id={`criterion-${index}-requirement-help`} className="text-xs text-secondary">
              Uses your language and embedding models to match CV passages and cite verbatim evidence.
            </p>
          </div>
        </div>
      )}
      {row.strategy === 'skill_presence' && (
        <div className="grid gap-1">
          <label className="field-label" htmlFor={`criterion-${index}-skill`}>
            {prefix} skill
          </label>
          <input
            id={`criterion-${index}-skill`}
            className={inputClass}
            value={row.config.skill}
            maxLength={200}
            placeholder="e.g. SQL"
            aria-invalid={errorFor(`criterion-${index}-skill`) ? true : undefined}
            aria-describedby={errorFor(`criterion-${index}-skill`) ? `criterion-${index}-skill-error` : undefined}
            onChange={(event) => onUpdateConfig(index, { skill: event.target.value })}
          />
          {errorFor(`criterion-${index}-skill`) && (
            <p id={`criterion-${index}-skill-error`} role="alert" className="text-xs text-danger">
              {errorFor(`criterion-${index}-skill`)}
            </p>
          )}
          <label className="mt-2 field-label" htmlFor={`criterion-${index}-alternative-skills`}>
            Alternative skills (optional)
          </label>
          <textarea
            id={`criterion-${index}-alternative-skills`}
            className={inputClass}
            rows={2}
            aria-invalid={errorFor(`criterion-${index}-alternative-skills`) ? true : undefined}
            aria-describedby={
              errorFor(`criterion-${index}-alternative-skills`)
                ? `criterion-${index}-alternative-skills-error criterion-${index}-alternative-skills-help`
                : `criterion-${index}-alternative-skills-help`
            }
            value={row.config.alternative_skills}
            onChange={(event) => onUpdateConfig(index, { alternative_skills: event.target.value })}
          />
          {errorFor(`criterion-${index}-alternative-skills`) && (
            <p id={`criterion-${index}-alternative-skills-error`} role="alert" className="text-xs text-danger">
              {errorFor(`criterion-${index}-alternative-skills`)}
            </p>
          )}
          <p id={`criterion-${index}-alternative-skills-help`} className="text-xs text-secondary">
            Enter one alternative per line. Any listed skill can satisfy this criterion.
          </p>
        </div>
      )}
      {duration && (
        <>
          <div className="grid gap-3 md:grid-cols-2">
            <div className="grid gap-1">
              <label className="field-label" htmlFor={`criterion-${index}-months`}>
                {prefix} minimum months
              </label>
              <input
                id={`criterion-${index}-months`}
                className={`${inputClass} tabular-nums`}
                type="number"
                min={0}
                max={1200}
                step={1}
                value={row.config.minimum_months}
                aria-invalid={errorFor(`criterion-${index}-months`) ? true : undefined}
                aria-describedby={errorFor(`criterion-${index}-months`) ? `criterion-${index}-months-error` : undefined}
                onChange={(event) => onUpdateConfig(index, { minimum_months: Number(event.target.value), years: '' })}
              />
              {errorFor(`criterion-${index}-months`) && (
                <p id={`criterion-${index}-months-error`} role="alert" className="text-xs text-danger">
                  {errorFor(`criterion-${index}-months`)}
                </p>
              )}
            </div>
            <div className="grid gap-1">
              <label className="field-label" htmlFor={`criterion-${index}-years`}>
                {prefix} years (optional)
              </label>
              <input
                id={`criterion-${index}-years`}
                className={inputClass}
                inputMode="decimal"
                value={row.config.years}
                placeholder="e.g. 2.5 → 30 months"
                aria-invalid={yearsInvalid || errorFor(`criterion-${index}-years`) ? true : undefined}
                aria-describedby={
                  yearsInvalid || errorFor(`criterion-${index}-years`) ? `criterion-${index}-years-error` : undefined
                }
                onChange={(event) => {
                  const text = event.target.value;
                  const months = monthsFromYears(text);
                  if (text === '') {
                    onUpdateConfig(index, { years: '' });
                  } else if (months === null) {
                    onUpdateConfig(index, { years: text });
                  } else {
                    onUpdateConfig(index, { years: text, minimum_months: months });
                  }
                }}
              />
              {(yearsInvalid || errorFor(`criterion-${index}-years`)) && (
                <p id={`criterion-${index}-years-error`} role="alert" className="text-xs text-danger">
                  {errorFor(`criterion-${index}-years`) ??
                    'Enter whole months directly; that year value is not exactly representable.'}
                </p>
              )}
            </div>
          </div>
          <div className="grid gap-1">
            <label className="field-label" htmlFor={`criterion-${index}-scope`}>
              Experience scope (optional)
            </label>
            <input
              id={`criterion-${index}-scope`}
              className={inputClass}
              value={row.config.scope_description}
              maxLength={21000}
              placeholder="Leave blank for all employment, or e.g. Backend software engineering"
              aria-describedby={`criterion-${index}-scope-help`}
              onChange={(event) => onUpdateConfig(index, { scope_description: event.target.value })}
            />
            <p id={`criterion-${index}-scope-help`} className="text-xs text-secondary">
              Leave blank to count all dated employment, or describe the target role, industry, or skill.
            </p>
          </div>
          <div className="grid gap-1">
            <span id={`criterion-${index}-work-types-label`} className="field-label">{prefix} accepted work types (optional)</span>
            <div
              id={`criterion-${index}-work-types`}
              role="group"
              aria-labelledby={`criterion-${index}-work-types-label`}
              className="flex flex-wrap gap-3 text-sm"
              aria-describedby={`criterion-${index}-work-types-help`}
            >
              {WORK_TYPES.map((type, typeIdx) => (
                <label key={type.value} className="flex cursor-pointer items-center gap-1.5 max-md:min-h-11">
                  <input
                    id={typeIdx === 0 ? `criterion-${index}-work-type-0` : undefined}
                    type="checkbox"
                    checked={row.config.accepted_work_types.includes(type.value)}
                    onChange={(event) =>
                      onUpdateConfig(index, {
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
            <p id={`criterion-${index}-work-types-help`} className="text-xs text-secondary">
              Leave all unchecked to count all work types, including jobs without an explicit full-time or part-time label.
            </p>
          </div>
        </>
      )}
    </fieldset>
  );
}
