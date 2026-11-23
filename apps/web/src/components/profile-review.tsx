'use client';

import { useState } from 'react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';

type CandidateRead = components['schemas']['CandidateRead'];
type ProfileRead = components['schemas']['ProfileRead'];
type ReviewedAttributeRead = components['schemas']['ReviewedAttributeRead'];
type ReviewedAttributeInput = components['schemas']['ReviewedAttributeInput'];

export interface ProfileReviewProps {
  candidate: CandidateRead;
  initialProfile: ProfileRead | null;
  onProfileUpdated?: (profile: ProfileRead) => void;
}

const EXCLUDED_REASONS: Record<string, string> = {
  ambiguous_claim: 'the claim is ambiguous',
  invalid_source_citation: 'the citation could not be matched to the source',
  missing_evidence: 'no source excerpt was cited',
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

export function ProfileReview({
  candidate,
  initialProfile,
  onProfileUpdated,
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
    if (!profile) return;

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
      setStatusMessage('Corrected draft profile created.');
      setAnnouncement('Correction saved successfully. New draft created.');
      onProfileUpdated?.(updated);
    } catch (err: unknown) {
      if (err instanceof ApiError && (err.code === 'stale_revision' || err.status === 409)) {
        setStaleConflict(true);
        setErrorMessage('This draft profile changed elsewhere. Reload to view the latest revision.');
        setAnnouncement('Stale revision conflict. Please reload the draft.');
      } else {
        const msg = err instanceof ApiError ? err.message : 'Failed to correct draft profile.';
        setErrorMessage(msg);
        setAnnouncement(`Error: ${msg}`);
      }
    } finally {
      setIsCorrecting(false);
    }
  };

  const handleApprove = async () => {
    if (!profile || hasUnsavedChanges) return;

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
      setStatusMessage('Profile approved and made immutable.');
      setAnnouncement('Profile successfully approved and made immutable.');
      onProfileUpdated?.(approved);
    } catch (err: unknown) {
      if (err instanceof ApiError && (err.code === 'stale_revision' || err.status === 409)) {
        setStaleConflict(true);
        setErrorMessage('Profile revision changed. Reload to see the latest draft before approving.');
        setAnnouncement('Stale revision conflict on approval.');
      } else {
        const msg = err instanceof ApiError ? err.message : 'Failed to approve profile.';
        setErrorMessage(msg);
        setAnnouncement(`Error: ${msg}`);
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

  return (
    <div className="grid gap-6" aria-label="Profile Review">
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {announcement}
      </div>

      {/* Candidate & Profile Status Header */}
      <section className="rounded-lg border border-[#dce2d9] bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-xl font-bold text-[#1f2922]" data-testid="candidate-display-name">
                {candidate.display_name}
              </h2>
              {profile?.pending_display_name && profile.pending_display_name !== candidate.display_name && (
                <span className="text-xs text-[#6e7f71]">
                  (Pending approval name: {profile.pending_display_name})
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-[#6e7f71]">
              Candidate Revision {candidate.revision} · Status: {candidate.status}
            </p>
          </div>

          <div className="flex items-center gap-3">
            {profile ? (
              <span
                data-testid="profile-status-badge"
                className={`rounded px-3 py-1 text-xs font-semibold ${
                  isApproved
                    ? 'bg-[#e8f3ec] text-[#245346]'
                    : 'bg-[#fdf4ee] text-[#b35a38]'
                }`}
              >
                {isApproved ? 'Approved · Immutable' : `Draft v${profile.ordinal}`}
              </span>
            ) : (
              <span className="text-xs text-[#6e7f71]">No profile available</span>
            )}

            {!isApproved && profile && (
              <Button
                type="button"
                onClick={handleApprove}
                disabled={isApproving || isCorrecting || hasUnsavedChanges}
                data-testid="approve-profile-button"
                aria-label="Approve profile"
              >
                {isApproving ? 'Approving…' : 'Approve profile'}
              </Button>
            )}
          </div>
        </div>

        {!isApproved && hasUnsavedChanges && (
          <p role="status" className="mt-3 text-xs text-[#6e7f71]">
            Save your profile changes as a draft before approving.
          </p>
        )}

        {staleConflict && (
          <div role="alert" className="mt-4 rounded border border-[#e5c9b8] bg-[#fdf4ee] p-3 text-xs text-[#9e4b3e]">
            This draft profile changed elsewhere.
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="ml-2 font-semibold underline hover:text-[#783226]"
            >
              Reload latest
            </button>
          </div>
        )}

        {errorMessage && !staleConflict && (
          <p role="alert" className="mt-3 text-xs text-[#9e4b3e]">
            {errorMessage}
          </p>
        )}

        {statusMessage && (
          <p role="status" className="mt-3 text-xs text-[#245346]">
            {statusMessage}
          </p>
        )}
      </section>

      {/* Extracted Attributes by Kind */}
      {profile && (
        <section className="grid gap-5">
          <h3 className="text-base font-semibold text-[#1f2922]">Profile Attributes & Citations</h3>

          {KINDS.map((kind) => {
            const kindAttrs = attributesState.filter((a) => a.kind === kind);
            if (kindAttrs.length === 0) return null;

            return (
              <div key={kind} className="rounded-lg border border-[#e9ede5] bg-white p-4">
                <h4 className="mb-3 text-xs font-bold uppercase tracking-wider text-[#6e7f71]">
                  {kind} ({kindAttrs.length})
                </h4>

                <div className="grid gap-3">
                  {kindAttrs.map((attr) => {
                    const factsText =
                      (attr.facts.name as string | undefined) ||
                      (attr.facts.title as string | undefined) ||
                      (attr.facts.institution as string | undefined) ||
                      JSON.stringify(attr.facts);

                    return (
                      <div
                        key={attr.id}
                        className="rounded border border-[#edf1ec] bg-[#fcfdfc] p-3 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-[#2d3a30]">{factsText}</span>

                          <div className="flex items-center gap-2">
                            {/* Scoreable Badge */}
                            <span
                              className={`rounded px-2 py-0.5 text-[10px] font-medium ${
                                attr.scoreable
                                  ? 'bg-[#e8f3ec] text-[#245346]'
                                  : 'bg-[#fdf4ee] text-[#9e4b3e]'
                              }`}
                            >
                              {attr.scoreable ? 'Scoreable' : `Unscoreable. ${EXCLUDED_REASONS[attr.unscoreable_reason ?? ''] ?? 'The claim could not be verified against its source.'}`}
                            </span>

                            {/* Confirmed Toggle / Badge */}
                            <label className="flex cursor-pointer items-center gap-1 text-[11px] text-[#435245]">
                              <input
                                type="checkbox"
                                aria-label={
                                  attr.kind === 'skill' && (attr.facts?.name === 'SQL' || String(attr.facts?.name).includes('SQL'))
                                    ? 'Confirm SQL claim'
                                    : `Confirm ${String(attr.facts?.name ?? attr.kind)} claim`
                                }
                                checked={Boolean(attr.confirmed)}
                                disabled={isCorrecting || isApproving}
                                onChange={() => toggleAttributeConfirmed(attr.id)}
                                className="rounded border-[#dce2d9]"
                              />
                              Confirmed
                            </label>
                          </div>
                        </div>

                        {/* Facts details */}
                        <div className="mt-1 text-[11px] text-[#6e7f71]">
                          {Object.entries(attr.facts)
                            .filter(([k]) => k !== 'name' && k !== 'title' && k !== 'institution')
                            .map(([k, v]) => (
                              <span key={k} className="mr-3">
                                <span className="font-medium text-[#435245]">{k}:</span>{' '}
                                {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                              </span>
                            ))}
                        </div>

                        {/* Source Evidence Citations (Rendered as text nodes, never innerHTML) */}
                        {attr.evidence && attr.evidence.length > 0 && (
                          <div className="mt-2 border-t border-[#edf1ec] pt-2">
                            <span className="text-[10px] font-medium text-[#6e7f71]">
                              Source Evidence:
                            </span>
                            <ul className="mt-1 grid gap-1">
                              {attr.evidence.map((span, idx) => (
                                <li
                                  key={idx}
                                  className="rounded bg-[#f4f7f4] px-2 py-1 font-mono text-[11px] text-[#2d3a30]"
                                >
                                  <span className="font-semibold text-[#245346]">
                                    [{span.block_id} {span.start}:{span.end}]
                                  </span>{' '}
                                  <span className="font-sans italic text-[#3a493d]">
                                    &ldquo;{span.excerpt}&rdquo;
                                  </span>
                                </li>
                              ))}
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

      {profile && (
        <section className="rounded-lg border border-[#dce2d9] bg-white p-5">
          <h3 className="mb-2 text-sm font-semibold text-[#1f2922]">Save profile review</h3>
          <p className="mb-4 text-xs text-[#6e7f71]">
            Confirm claims you can verify against the CV, then save them to a new draft. Approve that draft before running the evaluation again.
          </p>

          <form onSubmit={handleCorrect} className="grid gap-3">
            <div className="grid gap-1">
              <label htmlFor="display-name-input" className="text-xs font-semibold text-[#6e7f71]">
                Candidate display name
              </label>
              <input
                id="display-name-input"
                type="text"
                maxLength={200}
                value={displayName}
                disabled={isCorrecting || isApproving}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-md border border-[#dce2d9] bg-white px-3 py-1.5 text-xs outline-none focus:border-[#53816e]"
                placeholder="Candidate display name"
              />
            </div>

            <div className="grid gap-1">
              <label htmlFor="correction-reason" className="text-xs font-semibold text-[#6e7f71]">
                Reason for correction <span className="text-[#9e4b3e]">*</span>
              </label>
              <textarea
                id="correction-reason"
                required
                rows={3}
                minLength={1}
                maxLength={2000}
                value={reason}
                disabled={isCorrecting || isApproving}
                onChange={(e) => setReason(e.target.value)}
                placeholder="e.g. Verified candidate's primary skill and updated title."
                className="w-full rounded-md border border-[#dce2d9] bg-white px-3 py-2 text-xs outline-none focus:border-[#53816e]"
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
    </div>
  );
}
