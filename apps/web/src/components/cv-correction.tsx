'use client';

import { useState } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { useMutation, useQuery } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { WorkspaceDialogFooter } from '@/components/workspace-dialog';
import { request } from '@/lib/api';

type MatchDocument = components['schemas']['MatchDocument'];
type Profile = components['schemas']['ProfileRead'];
type Attribute = components['schemas']['ReviewedAttributeInput'];
type Kind = Attribute['kind'];

const fieldStyle = 'field';
const fields: Record<Kind, string[]> = {
  skill: ['name'],
  employment: ['title', 'employer', 'description', 'skills', 'industry', 'role_labels', 'work_type', 'start_date', 'end_date'],
  education: ['institution', 'degree', 'field_of_study'],
  certification: ['name', 'issuer'],
  project: ['name', 'description', 'role', 'skills'],
  achievement: ['title', 'description'],
};
const workTypes = ['full_time', 'part_time', 'contract', 'freelance', 'self_employed', 'internship', 'volunteer', 'permanent'];
const dateFields = ['start_date', 'end_date'];

function attributeLabel(attribute: Attribute) {
  const title = attribute.facts.name ?? attribute.facts.title ?? attribute.facts.degree ?? attribute.facts.institution;
  return title ? `${attribute.kind} · ${title}` : attribute.kind;
}

function factText(fact: unknown) {
  if (Array.isArray(fact)) return fact.join(', ');
  if (typeof fact === 'object' && fact && 'value' in fact) return String(fact.value ?? '');
  return typeof fact === 'string' ? fact : '';
}

function updateFact(field: string, value: string) {
  if (dateFields.includes(field)) {
    if (!value) return null;
    return { value, precision: value.length === 4 ? 'year' : value.length === 7 ? 'month' : 'day' };
  }
  if (field === 'skills' || field === 'role_labels') return value.split(',').map((item) => item.trim()).filter(Boolean);
  return value.trim() || null;
}

function CorrectionForm({ profile, document, onSaved, onCancel }: {
  profile: Profile;
  document: MatchDocument;
  onSaved: (profile: Profile) => void;
  onCancel: () => void;
}) {
  const originals: Attribute[] = (profile.attributes ?? []).map((attr) => ({
    kind: attr.kind, facts: attr.facts, evidence: attr.evidence,
    claim_context: attr.claim_context, confirmed: attr.confirmed,
  }));
  const [index, setIndex] = useState(originals.length ? 0 : -1);
  const [kind, setKind] = useState<Kind>('skill');
  const [edited, setEdited] = useState<Record<string, string>>({});
  const [blockId, setBlockId] = useState('');
  const [excerpt, setExcerpt] = useState('');
  const [reason, setReason] = useState('');
  const [removed, setRemoved] = useState(false);
  const [context, setContext] = useState<Attribute['claim_context']>();
  const [formError, setFormError] = useState<string>();
  const original = originals[index];
  const activeKind = original?.kind ?? kind;
  const claimContext = context ?? original?.claim_context ?? {
    claim_type: 'self_reported_claim', responsibility: 'individual', negated: false,
  };
  const mutation = useMutation({
    mutationFn: (attributes: Attribute[]) => request<Profile>(`/profiles/${profile.id}/correct-for-ranking`, {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ attributes, reason, expected_revision: profile.revision }),
    }),
    onSuccess: onSaved,
  });

  function selectAttribute(selected: number) {
    setIndex(selected);
    setEdited({});
    setBlockId('');
    setExcerpt('');
    setRemoved(false);
    setContext(undefined);
    setFormError(undefined);
  }

  function save(event: React.FormEvent) {
    event.preventDefault();
    if (!reason.trim() || mutation.isPending) return;
    const attributes = [...originals];
    if (removed && original) {
      attributes.splice(index, 1);
    } else {
      const facts = { ...original?.facts };
      for (const [field, value] of Object.entries(edited)) {
        facts[field] = field === 'ongoing' ? value === 'true' : updateFact(field, value);
      }
      const block = document.blocks.find((block) => block.anchor === blockId);
      const text = excerpt.trim();
      const offset = block?.text.indexOf(text) ?? -1;
      if (!block || !text || offset < 0 || block.text.indexOf(text, offset + 1) >= 0) {
        setFormError('Paste a unique, exact excerpt from the selected CV passage.');
        return;
      }
      const start = Array.from(block.text.slice(0, offset)).length;
      const attr: Attribute = {
        kind: activeKind, facts, claim_context: claimContext,
        evidence: [{ block_id: block.anchor, excerpt: text, start, end: start + Array.from(text).length }],
        confirmed: false,
      };
      if (original) attributes[index] = attr;
      else attributes.push(attr);
    }
    setFormError(undefined);
    mutation.mutate(attributes);
  }

  return (
    <form aria-label="Correct extracted CV facts" className="flex min-h-0 flex-1 flex-col" onSubmit={save}>
      <div className="flex-1 space-y-3 overflow-y-auto px-[22px] py-5">
        <label className="grid gap-1"><span className="field-label">CV detail</span>
          <select className={fieldStyle} value={index} onChange={(event) => selectAttribute(Number(event.target.value))}>
            {originals.map((attribute, index) => <option key={index} value={index}>{attributeLabel(attribute)}</option>)}
            <option value={-1}>Add a missing detail</option>
          </select>
        </label>
        {original && <label className="check-label"><input type="checkbox" checked={removed} onChange={(event) => setRemoved(event.target.checked)} /> Remove this extracted detail</label>}
        {!removed && (
          <>
            {!original && <label className="grid gap-1"><span className="field-label">Detail type</span>
              <select className={fieldStyle} value={kind} onChange={(event) => { setKind(event.target.value as Kind); setEdited({}); }}>
                {Object.keys(fields).map((type) => <option key={type} value={type}>{type}</option>)}
              </select>
            </label>}
            <div className="grid gap-2 sm:grid-cols-2">
              {fields[activeKind].map((field) => (
                <label className="grid min-w-0 gap-1" key={field}>
                  <span className="field-label capitalize">{field.replaceAll('_', ' ')}</span>
                  {field === 'work_type' ? (
                    <select className={fieldStyle} value={edited[field] ?? factText(original?.facts[field])} onChange={(event) => setEdited({ ...edited, [field]: event.target.value })}>
                      <option value="">Unknown</option>
                      {workTypes.map((type) => <option key={type} value={type}>{type.replaceAll('_', ' ')}</option>)}
                    </select>
                  ) : (
                    <input className={fieldStyle} value={edited[field] ?? factText(original?.facts[field])}
                      placeholder={dateFields.includes(field) ? 'YYYY, YYYY-MM or YYYY-MM-DD' : undefined}
                      pattern={dateFields.includes(field) ? '[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?' : undefined}
                      onChange={(event) => setEdited({ ...edited, [field]: event.target.value })} />
                  )}
                </label>
              ))}
            </div>
            {activeKind === 'employment' && <label className="check-label">
              <input type="checkbox" checked={edited.ongoing === undefined ? Boolean(original?.facts.ongoing) : edited.ongoing === 'true'} onChange={(event) => setEdited({ ...edited, ongoing: String(event.target.checked) })} /> Current employment
            </label>}
            <label className="grid gap-1"><span className="field-label">Evidence type</span>
              <select className={fieldStyle} value={claimContext?.claim_type ?? 'self_reported_claim'} onChange={(event) => setContext({ ...claimContext, claim_type: event.target.value as NonNullable<Attribute['claim_context']>['claim_type'] })}>
                <option value="self_reported_claim">Listed or stated in the CV</option>
                <option value="contextual_evidence">Work example</option>
                <option value="ambiguous">Unclear</option>
              </select>
            </label>
            <label className="grid gap-1"><span className="field-label">Responsibility</span>
              <select className={fieldStyle} value={claimContext?.responsibility ?? 'individual'} onChange={(event) => setContext({ ...claimContext, responsibility: event.target.value as NonNullable<Attribute['claim_context']>['responsibility'] })}>
                <option value="individual">Individual</option><option value="team">Team</option><option value="unknown">Unknown</option>
              </select>
            </label>
            <label className="check-label"><input type="checkbox" checked={claimContext?.negated ?? false} onChange={(event) => setContext({ ...claimContext, negated: event.target.checked })} /> The CV explicitly denies this claim</label>
            <label className="grid gap-1"><span className="field-label">Source passage</span>
              <select className={fieldStyle} value={blockId} required onChange={(event) => {
                const block = document.blocks.find((block) => block.anchor === event.target.value);
                setBlockId(event.target.value);
                setExcerpt(block && block.text.length <= 500 ? block.text : '');
              }}>
                <option value="">Choose a passage</option>
                {document.blocks.map((block, index) => (
                  <option key={block.anchor} value={block.anchor}>{index + 1}. {block.text.trim().replace(/\s+/g, ' ').slice(0, 90)}</option>
                ))}
              </select>
            </label>
            <label className="grid gap-1"><span className="field-label">Exact CV excerpt</span>
              <textarea className={fieldStyle} value={excerpt} onChange={(event) => setExcerpt(event.target.value)} required rows={3} maxLength={1000} />
            </label>
          </>
        )}
        <label className="grid gap-1"><span className="field-label">Reason for correction</span>
          <textarea className={fieldStyle} maxLength={2000} value={reason} onChange={(event) => setReason(event.target.value)} required rows={2} />
        </label>
        {(formError || mutation.isError) && <p role="alert" className="feedback feedback-error">{formError ?? mutation.error?.message}</p>}
      </div>
      <WorkspaceDialogFooter>
        <Dialog.Close render={<Button type="button" variant="outline" disabled={mutation.isPending} onClick={onCancel} />}>
          Cancel
        </Dialog.Close>
        <Button type="submit" disabled={mutation.isPending || !reason.trim()}>
          {mutation.isPending ? 'Saving…' : 'Save correction'}
        </Button>
      </WorkspaceDialogFooter>
    </form>
  );
}

export function CVCorrection({ profileId, document, onSaved, onCancel }: {
  profileId: string;
  document: MatchDocument;
  onSaved: (profile: Profile) => void;
  onCancel: () => void;
}) {
  const profile = useQuery({
    queryKey: ['profile', profileId], queryFn: () => request<Profile>(`/profiles/${profileId}`),
  });
  if (profile.isError && !profile.data) return (
    <>
      <div className="px-[22px] py-5">
        <div className="action-row">
          <p role="alert" className="feedback feedback-error">Extracted CV facts could not be loaded.</p>
          <Button variant="outline" disabled={profile.isFetching} onClick={() => profile.refetch()}>Retry facts</Button>
        </div>
      </div>
      <WorkspaceDialogFooter>
        <Button variant="outline" onClick={onCancel}>Cancel</Button>
      </WorkspaceDialogFooter>
    </>
  );
  if (!profile.data) return (
    <>
      <div className="px-[22px] py-5">
        <p role="status" className="text-secondary">Loading extracted CV facts…</p>
      </div>
      <WorkspaceDialogFooter>
        <Button variant="outline" onClick={onCancel}>Cancel</Button>
      </WorkspaceDialogFooter>
    </>
  );
  return <CorrectionForm profile={profile.data} document={document} onSaved={onSaved} onCancel={onCancel} />;
}
