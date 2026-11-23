'use client';

import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';

type SuggestionRead = components['schemas']['SuggestionRead'];
type ProposedCriterion = components['schemas']['ProposedCriterion'];
type JobRead = components['schemas']['JobRead'];

export interface CriteriaSuggestionsProps {
  vacancyId: string;
  description: string;
  descriptionRevision: number;
  disabled?: boolean;
  unconfigured?: boolean;
  onCopyToEditor: (proposals: ProposedCriterion[]) => void;
}

export function CriteriaSuggestions({
  vacancyId,
  description,
  descriptionRevision,
  disabled = false,
  unconfigured = false,
  onCopyToEditor,
}: CriteriaSuggestionsProps) {
  const queryClient = useQueryClient();
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [copiedMessage, setCopiedMessage] = useState<string | null>(null);

  const suggestionsQuery = useQuery({
    queryKey: ['vacancy-suggestions', vacancyId],
    queryFn: () => request<SuggestionRead | null>(`/vacancies/${vacancyId}/suggestions`),
  });

  const requestSuggestions = useMutation({
    mutationFn: () =>
      request<JobRead>(`/vacancies/${vacancyId}/suggestions`, {
        method: 'POST',
      }),
    onSuccess: (job) => {
      setActiveJobId(job.id);
      setJobStatus(job.status);
      setErrorMessage(null);
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : 'Failed to request suggestions';
      setErrorMessage(msg);
    },
  });

  // Poll job until finished
  useEffect(() => {
    if (!activeJobId) return;

    const timer = setInterval(async () => {
      try {
        const job = await request<JobRead>(`/jobs/${activeJobId}`);
        setJobStatus(job.status);
        if (job.status === 'succeeded') {
          setActiveJobId(null);
          void queryClient.invalidateQueries({ queryKey: ['vacancy-suggestions', vacancyId] });
        } else if (job.status === 'failed' || job.status === 'cancelled') {
          setActiveJobId(null);
          setErrorMessage(
            job.safe_error ? `Suggestion generation ${job.status}: ${job.safe_error}` : `Suggestion job ${job.status}`
          );
        }
      } catch {
        // ignore transient poll errors
      }
    }, 1500);

    return () => clearInterval(timer);
  }, [activeJobId, vacancyId, queryClient]);

  const suggestion = suggestionsQuery.data;
  const proposals = suggestion?.draft?.proposals ?? [];
  const requirementsToReview = suggestion?.draft?.requirements_to_review ?? [];
  const hasGenerationError = Boolean(suggestion?.provenance?.generation_error);
  const stale = Boolean(suggestion && (suggestion.stale || suggestion.description_revision !== descriptionRevision));
  const isDescriptionEmpty = !description || description.trim() === '';
  const isSuggesting = requestSuggestions.isPending || activeJobId !== null;

  const handleCopySingle = (proposal: ProposedCriterion) => {
    if (stale) return;
    onCopyToEditor([proposal]);
    setCopiedMessage(`Copied "${proposal.name}" to editor.`);
    setTimeout(() => setCopiedMessage(null), 3000);
  };

  const handleCopyAll = () => {
    if (stale || proposals.length === 0) return;
    onCopyToEditor(proposals);
    setCopiedMessage(`Copied ${proposals.length} proposal(s) to editor.`);
    setTimeout(() => setCopiedMessage(null), 3000);
  };

  return (
    <div className="grid gap-4" aria-label="Criteria Suggestions from Description">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            disabled={disabled || isDescriptionEmpty || unconfigured || isSuggesting}
            onClick={() => requestSuggestions.mutate()}
          >
            {isSuggesting
              ? jobStatus === 'running'
                ? 'Analyzing description…'
                : 'Queueing suggestions…'
              : 'Suggest Criteria from Description'}
          </Button>
          {suggestion && !isSuggesting && !errorMessage && (
            <span role="status" className="rounded bg-[#e8f3ec] px-2 py-0.5 text-xs font-semibold text-[#245346]">
              {stale ? 'Suggestions outdated' :
                hasGenerationError ? 'Could not generate criteria. Review the listed requirements below.' :
                proposals.length > 0 ? 'Suggestions ready' : 'No criteria were suggested for this description.'}
            </span>
          )}
        </div>
        {proposals.length > 0 && (
          <Button
            type="button"
            variant="outline"
            aria-label="Use suggestions"
            disabled={disabled || stale || isSuggesting}
            onClick={handleCopyAll}
          >
            Use suggestions
          </Button>
        )}
      </div>

      {isDescriptionEmpty && (
        <p className="text-xs text-[#68746a]">
          Add a vacancy description above to generate automated criteria proposals.
        </p>
      )}

      {errorMessage && (
        <p role="alert" className="text-xs text-[#9e4b3e]">
          {errorMessage}
        </p>
      )}

      {copiedMessage && (
        <p role="status" className="text-xs text-[#245346]">
          {copiedMessage}
        </p>
      )}

      {stale && (
        <div
          role="alert"
          className="rounded-md border border-[#e5c9b8] bg-[#fdf4ee] p-3 text-xs text-[#9e4b3e]"
        >
          {suggestion?.description_revision !== descriptionRevision
            ? 'Job description was modified since these suggestions were generated. Generate new suggestions to use them.'
            : 'Generate new suggestions to use the current criteria rules.'}
        </div>
      )}

      {!stale && !isSuggesting && requirementsToReview.length > 0 && (
        <div className="grid gap-2 rounded-md border border-[#ffeeba] bg-[#fff8e6] p-3 text-xs text-[#785500]">
          <p className="font-semibold">Requirements without suggestions ({requirementsToReview.length})</p>
          <ul className="list-disc pl-5">
            {requirementsToReview.map((source) => (
              <li key={source.start + ':' + source.end}>{source.excerpt}</li>
            ))}
          </ul>
          {!disabled && <p>Use Add criterion below to enter any of these requirements.</p>}
        </div>
      )}

      {suggestion && !stale && !isSuggesting && !errorMessage && !disabled &&
        proposals.length === 0 && requirementsToReview.length === 0 && (
          <p className="text-xs text-[#68746a]">Use Add criterion below to enter a requirement manually.</p>
      )}

      {proposals.length > 0 && (
        <div className="grid gap-3 border-t border-[#e9ede5] pt-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold text-[#6e7f71]">
              Proposed Criteria ({proposals.length})
            </h3>
            <span className="text-[11px] text-[#68746a]">
              Unapproved drafts · Assign weights in the editor
            </span>
          </div>

          <ul className="grid gap-3" aria-label="Suggested criteria list">
            {proposals.map((proposal, idx) => (
              <li
                key={proposal.id ?? idx}
                className="grid gap-2 rounded-md border border-[#e9ede5] bg-[#f9faf8] p-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-[#2d3a30] text-sm">
                    {proposal.name}
                  </span>
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-[#e8f3ec] px-2 py-0.5 text-[11px] font-medium text-[#245346]">
                      {proposal.evaluation_strategy.replaceAll('_', ' ')}
                    </span>
                    <span className="text-[11px] text-[#435245]">
                      {proposal.priority === 'optional' ? 'Optional (nice to have)' :
                        proposal.priority === 'mandatory' ? 'Mandatory' :
                        proposal.priority === 'preferred' ? 'Preferred' : 'Review priority'}
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      disabled={disabled || stale || isSuggesting}
                      onClick={() => handleCopySingle(proposal)}
                    >
                      Copy to Editor
                    </Button>
                  </div>
                </div>

                {proposal.source?.excerpt && (
                  <div className="rounded bg-white p-2 border border-[#dce2d9] text-[11px] text-[#435245]">
                    <span className="font-semibold text-[#6e7f71]">Source excerpt: </span>
                    <span className="italic">&ldquo;{proposal.source.excerpt}&rdquo;</span>
                  </div>
                )}

                {proposal.clarifications && proposal.clarifications.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 pt-1">
                    <span className="text-[11px] font-semibold text-[#8a6100]">
                      Clarification flags:
                    </span>
                    {proposal.clarifications.map((flag, fi) => (
                      <span
                        key={fi}
                        className="rounded bg-[#fff3cd] border border-[#ffeeba] px-1.5 py-0.5 text-[10px] font-medium text-[#856404]"
                      >
                        {flag}
                      </span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
