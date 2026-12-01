'use client';

import { useState } from 'react';
import { createPortal } from 'react-dom';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, Check, CheckCircle2 } from 'lucide-react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { WorkspaceStatus } from '@/components/workspace-ui';
import { ApiError, request } from '@/lib/api';
import { formatDisplayDateTime, formatSourceSpan } from '@/lib/format';
import { notifyWorkspaceSync } from '@/lib/polling';

type CandidateRead = components['schemas']['CandidateRead'];
type ProfileRead = components['schemas']['ProfileRead'];
type ReviewedAttributeRead = components['schemas']['ReviewedAttributeRead'];
type ReviewedAttributeInput = components['schemas']['ReviewedAttributeInput'];

export interface ProfileReviewProps {
  candidate: CandidateRead;
  initialProfile: ProfileRead | null;
  onProfileUpdated?: (profile: ProfileRead) => void;
  approvalContainer?: HTMLDivElement | null;
  historyContainer?: HTMLDivElement | null;
}

const EXCLUDED_REASONS: Record<string, string> = {
  ambiguous_claim: 'the claim is ambiguous',
  invalid_source_citation: 'the citation could not be matched to the source',
  missing_evidence: 'no source excerpt was cited',
  unrelated_evidence: 'the cited excerpt does not support this claim',
  unsupported_facts: 'the claim is missing required facts',
};

const KINDS: Array<ReviewedAttributeRead['kind']> = [
  'skill',
  'employment',
  'education',
  'certification',
  'project',
  'achievement',
];

function formatFactLabel(key: string): string {
  const spaced = key.replaceAll('_', ' ').trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : key;
}

function formatFactValue(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string') {
    const trimmed = value.trim();
    return trimmed === '' ? null : trimmed;
  }
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'number') return String(value);
  if (Array.isArray(value)) {
    const items = value
      .map((item) => formatFactValue(item))
      .filter((item): item is string => item !== null);
    return items.length > 0 ? items.join(', ') : null;
  }
  if (typeof value === 'object') {
    if ('value' in value) {
      const inner = (value as { value?: unknown }).value;
      if (inner === null || inner === undefined) return 'Unknown';
      if (typeof inner === 'string' || typeof inner === 'number') {
        const text = String(inner).trim();
        return text === '' ? 'Unknown' : text;
      }
    }
    const serialized = JSON.stringify(value);
    return serialized && serialized !== '{}' ? serialized : null;
  }
  return String(value);
}

export function ProfileReview({
  candidate,
  initialProfile,
  onProfileUpdated,
  approvalContainer,
  historyContainer,
}: ProfileReviewProps) {
  const [profile, setProfile] = useState<ProfileRead | null>(initialProfile);
  const [attributesState, setAttributesState] = useState<ReviewedAttributeRead[]>(
    initialProfile?.attributes ?? []
  );
  const [displayName, setDisplayName] = useState(
    initialProfile?.pending_display_name || candidate.display_name
  );
  const [reason, setReason] = useState('');
  const [isCorrecting, setIsCorrecting] = useState(false);
  const [isApproving, setIsApproving] = useState(false);
  const [staleConflict, setStaleConflict] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState('');

  const [prevInitialProfile, setPrevInitialProfile] = useState(initialProfile);
  if (initialProfile !== prevInitialProfile) {
    setPrevInitialProfile(initialProfile);
    setProfile(initialProfile);
    setAttributesState(initialProfile?.attributes ?? []);
    setDisplayName(initialProfile?.pending_display_name || candidate.display_name);
  }

  const toggleAttributeConfirmed = (attributeId: string) => {
    setAttributesState((prev) =>
      prev.map((attr) =>
        attr.id === attributeId ? { ...attr, confirmed: !attr.confirmed } : attr
      )
    );
  };

  const handleCorrect = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!profile || isCorrecting || isApproving) return;

    const trimmedReason = reason.trim();
    if (!trimmedReason || trimmedReason.length > 2000) {
      setErrorMessage('Correction reason is required and must be between 1 and 2000 characters.');
      return;
    }

    setIsCorrecting(true);
    setErrorMessage(null);
    setStaleConflict(false);
    setStatusMessage(null);
    setAnnouncement('Submitting profile correction...');

    const reviewedInputs: ReviewedAttributeInput[] = attributesState.map((attr) => ({
      kind: attr.kind,
      facts: attr.facts,
      evidence: attr.evidence ?? [],
      claim_context: attr.claim_context ?? {
        claim_type: 'self_reported_claim',
        responsibility: 'individual',
        negated: false,
      },
      confirmed: Boolean(attr.confirmed),
    }));

    try {
      const updated = await request<ProfileRead>(`/profiles/${profile.id}/correct`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          expected_revision: profile.revision,
          reason: trimmedReason,
          attributes: reviewedInputs,
          display_name: displayName.trim() || null,
        }),
      });

      setProfile(updated);
      setAttributesState(updated.attributes ?? []);
      setReason('');
      setAnnouncement('');
      setStatusMessage('Corrected draft profile created.');
      onProfileUpdated?.(updated);
    } catch (err: unknown) {
      setAnnouncement('');
      if (err instanceof ApiError && (err.code === 'stale_revision' || err.status === 409)) {
        setStaleConflict(true);
        setErrorMessage('This draft profile changed elsewhere. Reload to view the latest revision.');
      } else {
        const msg = err instanceof ApiError ? err.message : 'Failed to correct draft profile.';
        setErrorMessage(msg);
      }
    } finally {
      setIsCorrecting(false);
    }
  };

  const handleApprove = async () => {
    if (!profile || hasUnsavedChanges || isCorrecting || isApproving) return;

    setIsApproving(true);
    setErrorMessage(null);
    setStaleConflict(false);
    setStatusMessage(null);
    setAnnouncement('Approving profile...');

    try {
      const approved = await request<ProfileRead>(`/profiles/${profile.id}/approve`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          expected_revision: profile.revision,
        }),
      });

      setProfile(approved);
      setAttributesState(approved.attributes ?? []);
      setAnnouncement('');
      setStatusMessage('Profile approved and made immutable.');
      notifyWorkspaceSync('profile-approved');
      onProfileUpdated?.(approved);
    } catch (err: unknown) {
      setAnnouncement('');
      if (err instanceof ApiError && (err.code === 'stale_revision' || err.status === 409)) {
        setStaleConflict(true);
        setErrorMessage('Profile revision changed. Reload to see the latest draft before approving.');
      } else {
        const msg = err instanceof ApiError ? err.message : 'Failed to approve profile.';
        setErrorMessage(msg);
      }
    } finally {
      setIsApproving(false);
    }
  };

  const isApproved = profile?.status === 'approved';
  const hasUnsavedConfirmations = attributesState.some(
    (attr, index) => Boolean(attr.confirmed) !== Boolean(profile?.attributes?.[index]?.confirmed)
  );

  const hasUnsavedName = displayName.trim() !== (profile?.pending_display_name ?? candidate.display_name);
  const hasUnsavedChanges = hasUnsavedConfirmations || hasUnsavedName;
  const spanUsage = new Map<string, number>();
  for (const attr of attributesState) {
    for (const span of attr.evidence ?? []) {
      const key = `${span.block_id}:${span.start}:${span.end}`;
      spanUsage.set(key, (spanUsage.get(key) ?? 0) + 1);
    }
  }

  const previousApprovedId = profile?.base_approved_profile_id ??
    (candidate.approved_profile_version_id !== profile?.id ? candidate.approved_profile_version_id : null);
  const previousApproved = useQuery({
    queryKey: ['profile', previousApprovedId],
    queryFn: () => request<ProfileRead>(`/profiles/${previousApprovedId}`),
    enabled: Boolean(previousApprovedId),
  });

  const approval = !isApproved && profile && (
    <Button
      type="button"
      onClick={handleApprove}
      disabled={isApproving || isCorrecting || hasUnsavedChanges}
      data-testid="approve-profile-button"
    >
      <Check className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
      {isApproving ? 'Approving…' : 'Approve profile'}
    </Button>
  );

  const history = profile && (
    <section aria-labelledby="profile-history-heading">
      <h2 id="profile-history-heading" className="section-header">Version history</h2>
      <div className="workspace-card workspace-section grid gap-2">
          <ul className="grid gap-2">
            {[profile, previousApproved.data].flatMap((version) => version ? [version] : []).map((version) => (
              <li className="border-b border-border pb-2 last:border-b-0" key={version.id}>
                <p><strong>Version {version.ordinal}</strong> · {version.status === 'approved' ? 'Approved' : 'Draft'}</p>
                <time className="metadata" dateTime={version.created_at}>{formatDisplayDateTime(version.created_at)}</time>
                {typeof version.provenance.correction_reason === 'string' && (
                  <p className="text-secondary">Correction reason · {version.provenance.correction_reason}</p>
                )}
              </li>
            ))}
          </ul>
          {previousApproved.isError && <div className="action-row">
            <p role="alert" className="feedback feedback-error">Previous approved version could not be loaded.</p>
            <Button variant="outline" disabled={previousApproved.isFetching} onClick={() => previousApproved.refetch()}>Retry version</Button>
          </div>}
      </div>
    </section>
  );

  return (
    <div className="grid gap-4">
      <div aria-live="polite" aria-atomic="true" className="sr-only">{announcement}</div>
      <section className="border-b border-border pb-3">
        <div className="action-row">
          {profile ? (
            <span data-testid="profile-status-badge">
              <WorkspaceStatus tone={isApproved ? 'good' : 'warning'}>
                {isApproved ? 'Approved · Immutable' : `Draft v${profile.ordinal}`}
              </WorkspaceStatus>
            </span>
          ) : <p className="text-secondary">No profile available.</p>}
          {approvalContainer ? createPortal(approval, approvalContainer) : approval}
        </div>
        {profile?.pending_display_name && profile.pending_display_name !== candidate.display_name && (
          <p className="metadata mt-2">Pending approval name · {profile.pending_display_name}</p>
        )}

        {!isApproved && hasUnsavedChanges && (
          <p role="status" className="metadata mt-3">
            Save your profile changes as a draft before approving.
          </p>
        )}

        {staleConflict && (
          <div role="alert" className="feedback feedback-error mt-3">
            This draft profile changed elsewhere.
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="ml-2 inline-flex items-center font-semibold underline hover:text-danger max-md:min-h-11"
            >
              Reload latest
            </button>
          </div>
        )}

        {errorMessage && !staleConflict && (
          <p role="alert" className="feedback feedback-error mt-3">
            {errorMessage}
          </p>
        )}

        {statusMessage && (
          <p role="status" className="feedback feedback-success mt-3">
            {statusMessage}
          </p>
        )}
      </section>

      {profile && (
        <section className="grid gap-2 border-b border-border pb-4">
          <h3>Save profile review</h3>
          <p className="metadata">Confirm facts you can verify against the original CV and save your changes as a draft.</p>

          <form aria-label="Save profile review" onSubmit={handleCorrect} className="grid gap-3">
            <div className="grid gap-1">
              <label htmlFor="display-name-input" className="field-label">
                Candidate display name
              </label>
              <input
                id="display-name-input"
                type="text"
                maxLength={200}
                value={displayName}
                disabled={isCorrecting || isApproving}
                onChange={(e) => setDisplayName(e.target.value)}
                className="field"
                placeholder="Candidate display name"
              />
            </div>

            <div className="grid gap-1">
              <label htmlFor="correction-reason" className="field-label">
                Reason for correction <span className="text-danger">*</span>
              </label>
              <textarea
                id="correction-reason"
                required
                rows={2}
                minLength={1}
                maxLength={2000}
                value={reason}
                disabled={isCorrecting || isApproving}
                onChange={(e) => setReason(e.target.value)}
                className="field"
                placeholder="Describe the verified updates or confirmations"
              />
            </div>

            <div>
              <Button
                type="submit"
                disabled={isCorrecting || isApproving || reason.trim() === ''}
                data-testid="submit-correction-button"
              >
                {isCorrecting ? 'Creating Draft…' : 'Save Review as Draft'}
              </Button>
            </div>
          </form>
        </section>
      )}

      {profile && (
        <section className="grid gap-3">
          <h3>Extracted CV facts</h3>

          {KINDS.map((kind) => {
            const kindAttrs = attributesState.filter((a) => a.kind === kind);
            if (kindAttrs.length === 0) return null;

            return (
              <div key={kind} className="border-t border-border pt-2">
                <h4 className="mb-2 capitalize">
                  {kind} ({kindAttrs.length})
                </h4>

                <div className="divide-y divide-border">
                  {kindAttrs.map((attr) => {
                    const factsText =
                      (attr.facts.name as string | undefined) ||
                      (attr.facts.title as string | undefined) ||
                      (attr.facts.institution as string | undefined) ||
                      JSON.stringify(attr.facts);

                    const factEntries = Object.entries(attr.facts)
                      .filter(([k]) => k !== 'name' && k !== 'title' && k !== 'institution')
                      .map(([k, v]) => [formatFactLabel(k), formatFactValue(v)] as const)
                      .filter((entry): entry is readonly [string, string] => entry[1] !== null);

                    return (
                      <div
                        key={attr.id}
                        className="py-3 first:pt-0 last:pb-0"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-foreground">{factsText}</span>

                          <div className="action-row">
                            <span
                              className={`inline-flex items-center gap-1.5 text-xs ${
                                attr.scoreable && !attr.extraction_gaps?.length
                                  ? 'text-secondary'
                                  : 'font-medium text-danger'
                              }`}
                            >
                              {attr.scoreable && !attr.extraction_gaps?.length ? (
                                <CheckCircle2 className="size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                              ) : (
                                <AlertTriangle className="size-3.5 shrink-0" strokeWidth={1.65} aria-hidden="true" />
                              )}
                              <span>
                                {attr.scoreable
                                  ? attr.extraction_gaps?.length
                                    ? `Partial evidence. Missing source excerpt for: ${attr.extraction_gaps.join(', ')}.`
                                    : 'Scoreable'
                                  : `Unscoreable. ${EXCLUDED_REASONS[attr.unscoreable_reason ?? ''] ?? 'The claim could not be verified against its source.'}`}
                              </span>
                            </span>

                            <label className="flex cursor-pointer items-center gap-2 metadata max-md:min-h-11">
                              <input
                                type="checkbox"
                                aria-label={`Confirm ${String(attr.facts?.name ?? factsText)} claim`}
                                checked={Boolean(attr.confirmed)}
                                disabled={isCorrecting || isApproving}
                                onChange={() => toggleAttributeConfirmed(attr.id)}
                              />
                              Confirmed
                            </label>
                          </div>
                        </div>

                        {factEntries.length > 0 && (
                          <div className="metadata mt-1">
                            {factEntries.map(([label, val]) => (
                              <span key={label} className="mr-3">
                                <span className="font-medium text-secondary">{label}:</span>{' '}
                                {val}
                              </span>
                            ))}
                          </div>
                        )}

                        {attr.evidence && attr.evidence.length > 0 && (
                          <div className="mt-2 border-t border-border pt-2">
                            <span className="text-xs font-medium text-secondary">
                              Original CV excerpts
                            </span>
                            <ul className="mt-1 grid gap-1">
                              {attr.evidence.map((span, idx) => {
                                const spanKey = `${span.block_id}:${span.start}:${span.end}`;
                                const shared = (spanUsage.get(spanKey) ?? 0) > 1;
                                return (
                                  <li
                                    key={idx}
                                    className="border-l-2 border-control px-2 py-1"
                                  >
                                    <span className="metadata font-medium text-secondary">
                                      {formatSourceSpan(span.block_id)}
                                    </span>{' '}
                                    <span className="text-foreground">
                                      &ldquo;{span.excerpt}&rdquo;
                                    </span>
                                    {shared && (
                                      <span className="metadata ml-2">(shared excerpt)</span>
                                    )}
                                  </li>
                                );
                              })}
                            </ul>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </section>
      )}
      {historyContainer ? createPortal(history, historyContainer) : history}
    </div>
  );
}
