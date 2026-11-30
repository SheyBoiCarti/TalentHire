'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Dialog } from '@base-ui/react/dialog';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Info, Plus, Sparkles, X } from 'lucide-react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { STRATEGIES } from '@/components/criteria-editor';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';
import { ApiError, request } from '@/lib/api';

type SuggestionRead = components['schemas']['SuggestionRead'];
type ProposedCriterion = components['schemas']['ProposedCriterion'];
type JobRead = components['schemas']['JobRead'];

function sourceSentence(description: string, source: ProposedCriterion['source']) {
  const text = Array.from(description);
  const before = text.slice(0, source.start).join('').split(/[\r\n]+|(?<=[.!?])[^\S\r\n]+/).at(-1) ?? '';
  const after = text.slice(source.end).join('');
  const rest = /[.!?]$/.test(source.excerpt) && /^\s/.test(after)
    ? '' : after.match(/^[^\r\n]*?(?:[.!?](?=\s|$)|(?=[\r\n])|$)/)?.[0] ?? '';
  return `${before}${source.excerpt}${rest}`.trim();
}

export interface CriteriaSuggestionsProps {
  vacancyId: string;
  description: string;
  descriptionRevision: number;
  disabled?: boolean;
  unconfigured?: boolean;
  actionsContainer?: HTMLDivElement | null;
  onCopyToEditor: (proposals: ProposedCriterion[]) => void;
}

export function CriteriaSuggestions({
  vacancyId,
  description,
  descriptionRevision,
  disabled = false,
  unconfigured = false,
  onCopyToEditor,
  actionsContainer,
}: CriteriaSuggestionsProps) {
  const queryClient = useQueryClient();
  const [modalOpen, setModalOpen] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [copiedMessage, setCopiedMessage] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);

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
      setActiveJobId(job.status === 'succeeded' ? null : job.id);
      setJobStatus(job.status);
      setErrorMessage(null);
      setCopiedMessage(null);
      if (job.status === 'succeeded') void queryClient.invalidateQueries({ queryKey: ['vacancy-suggestions', vacancyId] });
    },
    onError: (err) => {
      const msg = err instanceof ApiError ? err.message : 'Failed to request suggestions';
      setErrorMessage(msg);
    },
  });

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
            'Suggestions could not be generated. Try again or enter the criteria manually.'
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
  const selectedProposals = proposals.filter((proposal) => proposal.id && selected.includes(proposal.id));
  const dismiss = useMutation({
    mutationFn: ({ runId, proposalId }: { runId: string; proposalId?: string }) =>
      request<SuggestionRead>(`/vacancies/${vacancyId}/suggestions/${runId}${proposalId ? `?proposal_id=${proposalId}` : ''}`, { method: 'DELETE' }),
    onSuccess: (updated) => {
      queryClient.setQueryData(['vacancy-suggestions', vacancyId], updated);
      setErrorMessage(null);
      setCopiedMessage(null);
    },
    onError: (failure) => {
      setErrorMessage(failure instanceof Error ? failure.message : 'Suggestions could not be updated.');
      void queryClient.invalidateQueries({ queryKey: ['vacancy-suggestions', vacancyId] });
    },
  });

  const handleCopySingle = (proposal: ProposedCriterion) => {
    if (disabled || stale || isSuggesting) return;
    onCopyToEditor([proposal]);
    setCopiedMessage(`Added ${proposal.name} to the draft.`);
  };

  const handleAddSelected = () => {
    if (disabled || stale || isSuggesting || selectedProposals.length === 0) return;
    onCopyToEditor(selectedProposals);
    setCopiedMessage(`Added ${selectedProposals.length} selected criteria to the draft.`);
    setSelected([]);
  };

  const triggerSuggestions = () => {
    setModalOpen(true);
    requestSuggestions.mutate();
  };

  const suggestAction = (
    <Button
      type="button"
      variant="outline"
      disabled={disabled || isDescriptionEmpty || unconfigured || isSuggesting}
      onClick={triggerSuggestions}
    >
      <Sparkles className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
      {isSuggesting
        ? jobStatus === 'running'
          ? 'Analyzing description…'
          : 'Queueing suggestions…'
        : 'Suggest criteria'}
    </Button>
  );

  const showPanel = !actionsContainer || suggestionsQuery.isPending || suggestionsQuery.isError || Boolean(suggestion)
    || unconfigured || isDescriptionEmpty || isSuggesting || Boolean(errorMessage) || Boolean(copiedMessage);

  const statusText = suggestion && !isSuggesting && !errorMessage
    ? stale ? 'Suggestions outdated' :
      hasGenerationError ? 'Could not generate criteria. Review the listed requirements below.' :
      proposals.length > 0 ? `${proposals.length} suggestion${proposals.length === 1 ? '' : 's'} ready` : 'No criteria were suggested for this description.'
    : null;

  const suggestionsBody = (
    <div className="grid gap-3">
      {isSuggesting && (
        <p role="status" className="metadata">
          {jobStatus === 'running' ? 'Analyzing job description for criteria suggestions…' : 'Queueing suggestion request…'}
        </p>
      )}
      {suggestionsQuery.isPending && <p role="status" className="metadata">Loading suggestions…</p>}
      {suggestionsQuery.isError && (
        <div className="grid justify-items-start gap-2">
          <p role="alert" className="feedback feedback-error">Suggestions could not be loaded.</p>
          <Button variant="outline" disabled={suggestionsQuery.isFetching} onClick={() => suggestionsQuery.refetch()}>Retry suggestions</Button>
        </div>
      )}
      {unconfigured && <p className="metadata">Configure a language model in <Link href="/settings" className="text-link">AI settings</Link> to generate suggestions.</p>}
      {isDescriptionEmpty && (
        <p className="text-xs text-secondary">
          Add a job description on Overview to get suggestions.
        </p>
      )}

      {errorMessage && (
        <p role="alert" className="feedback feedback-error">
          {errorMessage}
        </p>
      )}

      {copiedMessage && (
        <p role="status" className="feedback feedback-success">
          {copiedMessage}
        </p>
      )}

      {stale && (
        <div role="alert" className="feedback feedback-warning">
          {suggestion?.description_revision !== descriptionRevision
            ? 'Job description was modified since these suggestions were generated. Generate new suggestions to use them.'
            : 'Generate new suggestions to use the current criteria rules.'}
        </div>
      )}

      {!stale && !isSuggesting && requirementsToReview.length > 0 && (
        <div className="grid gap-2 border-l-2 border-control bg-muted p-3 text-xs text-foreground">
          <p className="inline-flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
            <span>Requirements without suggestions ({requirementsToReview.length})</span>
          </p>
          <ul className="list-disc pl-5 text-secondary">
            {requirementsToReview.map((source) => (
              <li key={source.start + ':' + source.end}>{source.excerpt}</li>
            ))}
          </ul>
          {!disabled && <p className="text-secondary">Use Add a criterion to enter any of these requirements.</p>}
        </div>
      )}

      {suggestion && !stale && !isSuggesting && !errorMessage && !disabled &&
        proposals.length === 0 && requirementsToReview.length === 0 && (
          <p className="text-xs text-secondary">Use Add a criterion to enter a requirement manually.</p>
      )}

      {proposals.length > 0 && (
        <div className="grid gap-3 border-t border-border pt-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Suggestions</h3>
            {suggestion && (
              <div className="action-row">
                {proposals.length > 1 && (
                  <Button type="button" variant="outline" size="sm" disabled={disabled || stale || isSuggesting || dismiss.isPending} onClick={() => {
                    if (disabled || stale || isSuggesting) return;
                    onCopyToEditor(proposals);
                    setSelected([]);
                    setCopiedMessage(`Added ${proposals.length} criteria to the draft.`);
                  }}>
                    Add all
                  </Button>
                )}
                <Button type="button" variant="outline" size="sm" disabled={disabled || stale || isSuggesting || dismiss.isPending || !selectedProposals.length} onClick={handleAddSelected}>
                  Add selected
                </Button>
                <Button type="button" variant="ghost" size="sm" disabled={disabled || isSuggesting || dismiss.isPending} onClick={() => dismiss.mutate({ runId: suggestion.id })}>
                  Clear suggestions
                </Button>
              </div>
            )}
          </div>

          <ul className="divide-y divide-border" aria-label="Suggested criteria list">
            {proposals.map((proposal, idx) => (
              <li
                key={proposal.id ?? idx}
                className="grid gap-2 py-3 text-xs first:pt-0 last:pb-0"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="check-label font-semibold text-foreground">
                    <input type="checkbox" checked={Boolean(proposal.id && selected.includes(proposal.id))} disabled={disabled || stale || !proposal.id} onChange={(event) => {
                      const id = proposal.id;
                      if (id) setSelected((previous) => event.target.checked ? [...previous, id] : previous.filter((value) => value !== id));
                    }} />
                    {proposal.name}
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs text-secondary">
                      {(STRATEGIES.find((item) => item.value === proposal.evaluation_strategy)?.label ?? proposal.evaluation_strategy.replaceAll('_', ' '))} · {proposal.priority === 'optional' ? 'Optional (nice to have)' :
                        proposal.priority === 'mandatory' ? 'Required' :
                        proposal.priority === 'preferred' ? 'Preferred' : 'Review priority'}
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      aria-label={`Add ${proposal.name}`}
                      disabled={disabled || stale || isSuggesting}
                      onClick={() => handleCopySingle(proposal)}
                    >
                      <Plus className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
                      Add
                    </Button>
                    <Button type="button" variant="ghost" size="sm" aria-label={`Dismiss ${proposal.name}`} disabled={disabled || isSuggesting || dismiss.isPending || !proposal.id} onClick={() => {
                      if (suggestion && proposal.id) dismiss.mutate({ runId: suggestion.id, proposalId: proposal.id });
                    }}>
                      <X className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
                      Dismiss
                    </Button>
                  </div>
                </div>

                {proposal.source?.excerpt && (
                  <blockquote className="border-l-2 border-input-border pl-3 text-xs text-secondary italic">
                    &ldquo;{stale ? proposal.source.excerpt : sourceSentence(description, proposal.source)}&rdquo;
                  </blockquote>
                )}

                {proposal.clarifications && proposal.clarifications.length > 0 && (
                  <div className="flex flex-wrap items-start gap-2 border-l-2 border-control bg-muted px-2.5 py-1.5 text-xs text-foreground">
                    <Info className="mt-0.5 size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                    <span className="text-secondary">
                      <strong className="font-medium text-foreground">Clarification flags:</strong>{' '}
                      {proposal.clarifications.join(' · ')}
                    </span>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );

  return (
    <>
      {actionsContainer && createPortal(suggestAction, actionsContainer)}
      {showPanel && (
        <section aria-labelledby="suggestions-title">
          <h2 id="suggestions-title" className="section-header">Suggestions from job description</h2>
          <div className="workspace-card workspace-section grid gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              {!actionsContainer && suggestAction}
              {statusText && (
                <span role="status" className="text-xs font-medium text-secondary">
                  {statusText}
                </span>
              )}
              {suggestion && (proposals.length > 0 || requirementsToReview.length > 0) && (
                <Button type="button" variant="outline" size="sm" onClick={() => setModalOpen(true)}>
                  Review suggestions
                </Button>
              )}
            </div>
            {unconfigured && <p className="metadata">Configure a language model in <Link href="/settings" className="text-link">AI settings</Link> to generate suggestions.</p>}
            {isDescriptionEmpty && (
              <p className="text-xs text-secondary">
                Add a job description on Overview to get suggestions.
              </p>
            )}
            {copiedMessage && !modalOpen && (
              <p role="status" className="text-xs text-primary">
                {copiedMessage}
              </p>
            )}
          </div>
        </section>
      )}
      {modalOpen && (
        <WorkspaceDialog
          label="Suggestions from job description"
          onClose={() => setModalOpen(false)}
        >
          <WorkspaceDialogHeader
            title="Suggestions from job description"
            description="Review proposed criteria and add them to your draft."
          />
          <div className="min-h-0 flex-1 overflow-y-auto px-[22px] py-5">
            {suggestionsBody}
          </div>
          <WorkspaceDialogFooter>
            <Dialog.Close render={<Button type="button" />}>Done</Dialog.Close>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
      )}
    </>
  );
}
