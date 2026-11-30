'use client';

import Link from 'next/link';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Check, ChevronRight, FileText, Info, Pencil, Star } from 'lucide-react';
import type { components } from '@api-types';
import { CVCorrection } from '@/components/cv-correction';
import { citationPage, OriginalCV, type Citation } from '@/components/original-cv';
import { Button, buttonVariants } from '@/components/ui/button';
import { WorkspaceDialog } from '@/components/workspace-dialog';
import { WorkspaceStatus } from '@/components/workspace-ui';
import { WorkspaceTop } from '@/components/workspace-page';
import { vacancyHref } from '@/lib/vacancy-location';
import { ApiError, request } from '@/lib/api';
import {
  hasMatchStatusChanged,
  matchStatusRefetchInterval,
  notifyWorkspaceSync,
  subscribeWorkspaceSync,
} from '@/lib/polling';

type MatchDetail = components['schemas']['MatchDetail'];
type MatchStatus = components['schemas']['MatchStatus'];
type ReviewRead = components['schemas']['ReviewRead'];

export function scoreText(score: number) {
  return `${score} out of 100`;
}

export const assessmentStates: Record<components['schemas']['RankedCriterion']['state'], string> = {
  supported: 'Supported',
  partially_supported: 'Partly supported',
  contradicted: 'Requirement unmet',
  not_demonstrated: 'Evidence missing',
  needs_review: 'Evidence unclear',
  conflicting_evidence: 'Conflicting evidence',
};
const inputClass = 'field';

function ReviewEditor({ applicationId, shortlisted, action, onSaved, onCancel }: {
  applicationId: string;
  shortlisted: boolean;
  action: 'shortlist' | 'note';
  onSaved: () => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState('');
  const review = useMutation({
    mutationFn: () => request<ReviewRead>(`/applications/${applicationId}/review`, {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify(action === 'note' ? { note: text } : { shortlisted: !shortlisted, reason: text }),
    }),
    onSuccess: onSaved,
  });
  return (
    <form aria-label={action === 'note' ? 'Add note' : 'Change shortlist'} className="grid max-h-[36dvh] shrink-0 gap-2 overflow-y-auto border-b border-border bg-selected px-4 py-3"
      onSubmit={(event) => { event.preventDefault(); if (text.trim() && !review.isPending) review.mutate(); }}>
      <label className="grid gap-1 text-sm">
        {action === 'note' ? 'Note' : 'Reason for changing the shortlist'}
        <textarea autoFocus className={inputClass} rows={2} required value={text} maxLength={action === 'note' ? 10000 : 2000} onChange={(event) => setText(event.target.value)} />
      </label>
      {review.isError && <p role="alert" className="feedback feedback-error">{review.error.message}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={!text.trim() || review.isPending}>{review.isPending ? 'Saving…' : action === 'note' ? 'Save note' : shortlisted ? 'Remove from shortlist' : 'Confirm shortlist'}</Button>
        <Button type="button" variant="outline" disabled={review.isPending} onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

export function MatchDialog({ vacancyId, vacancyTitle, applicationId, onClose }: { vacancyId: string; vacancyTitle: string; applicationId: string; onClose: () => void }) {
  const client = useQueryClient();
  const id = useId();
  const tabs = useRef<HTMLDivElement>(null);
  const cvPanel = useRef<HTMLElement>(null);
  const shortlistButton = useRef<HTMLButtonElement>(null);
  const noteButton = useRef<HTMLButtonElement>(null);
  const [view, setView] = useState<'match' | 'cv'>('match');
  const [location, setLocation] = useState<{ documentId?: string; page: number; selected?: { criterion: string; citation: Citation } }>();
  const [action, setAction] = useState<'shortlist' | 'note'>();
  const [correcting, setCorrecting] = useState(false);
  const [correctionId, setCorrectionId] = useState<string>();
  const [announcement, setAnnouncement] = useState('');
  const matchKey = useMemo(() => ['match', vacancyId, applicationId] as const, [vacancyId, applicationId]);
  const statusKey = useMemo(() => ['match-status', vacancyId, applicationId] as const, [vacancyId, applicationId]);
  const query = useQuery({
    queryKey: matchKey,
    queryFn: ({ signal }) => request<MatchDetail>(`/vacancies/${vacancyId}/applications/${applicationId}/match`, { signal }),
    refetchInterval: false,
  });
  const reviews = useQuery({
    queryKey: ['reviews', applicationId],
    queryFn: () => request<ReviewRead[]>(`/applications/${applicationId}/reviews`),
    enabled: query.isSuccess,
  });
  const match = query.data;
  const hasPendingCorrection = Boolean(correctionId && match?.profile_id !== correctionId);
  const statusQuery = useQuery({
    queryKey: statusKey,
    queryFn: ({ signal }) => request<MatchStatus>(`/vacancies/${vacancyId}/applications/${applicationId}/match/status`, { signal }),
    enabled: query.isSuccess,
    refetchIntervalInBackground: false,
    refetchInterval: (q) =>
      matchStatusRefetchInterval(
        q.state.data,
        hasPendingCorrection,
        q.state.error instanceof ApiError || query.error instanceof ApiError,
      ),
  });
  const statusData = statusQuery.data;
  const reviewCount = reviews.data?.length;
  useEffect(() => {
    if (hasMatchStatusChanged(match, reviewCount, statusData)) {
      void client.invalidateQueries({ queryKey: matchKey });
      void client.invalidateQueries({ queryKey: ['reviews', applicationId] });
      void client.invalidateQueries({ queryKey: ['ranking', vacancyId] });
    }
  }, [applicationId, client, match, matchKey, reviewCount, statusData, vacancyId]);
  useEffect(() => {
    return subscribeWorkspaceSync(() => {
      void client.invalidateQueries({ queryKey: statusKey });
    });
  }, [client, statusKey]);
  const breakdownId = `${id}-breakdown`;
  const cvId = `${id}-cv`;
  const cvTab = `${id}-cv-tab`;
  const matchTab = `${id}-match-tab`;
  const currentLocation = location?.documentId === match?.document?.id ? location : undefined;
  const selected = currentLocation?.selected;
  const correctionStatus = correctionId
    ? match?.profile_id === correctionId ? 'Match updated.' : 'Correction saved. Updating the match…'
    : '';

  function closeReview() {
    setAction(undefined);
    const button = action === 'note' ? noteButton : shortlistButton;
    requestAnimationFrame(() => button.current?.focus());
  }

  function chooseCitation(criterion: string, citation: Citation) {
    setLocation({ documentId: match?.document?.id, page: citationPage(citation) ?? 1, selected: { criterion, citation } });
    setView('cv');
    if (tabs.current?.offsetParent) requestAnimationFrame(() => cvPanel.current?.focus());
  }

  function refresh() {
    void client.invalidateQueries({ queryKey: matchKey });
    void client.invalidateQueries({ queryKey: statusKey });
    void client.invalidateQueries({ queryKey: ['ranking', vacancyId] });
    void client.invalidateQueries({ queryKey: ['reviews', applicationId] });
    notifyWorkspaceSync('match-updated');
  }

  return (
    <WorkspaceDialog label={match ? `Match for ${match.name}` : 'Applicant match'} placement="workspace" onClose={onClose}>
      <WorkspaceTop className="match-top" trail={[
        { label: 'Vacancies', href: '/vacancies' },
        { label: vacancyTitle, href: vacancyHref(vacancyId, { tab: 'overview' }) },
        { label: 'Match review' },
      ]} />
      <header className="match-header">
        <div className="workspace-toolbar">
          <Dialog.Close render={<Button variant="link" aria-label="Close" />}>
            <ArrowLeft className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
            Back to applicants
          </Dialog.Close>
          <span className="metadata">{vacancyTitle} / Match review</span>
        </div>
        <div className="page-header">
          <div>
            <Dialog.Title className="match-title">{match?.name ?? 'Applicant match'}</Dialog.Title>
            <p>{vacancyTitle}</p>
          </div>
          {match && <div className="action-row">
            <Link className={buttonVariants({ variant: 'outline' })} href={`/candidates/${match.candidate_id}?vacancy_id=${vacancyId}&application=${applicationId}`}>
              <FileText className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Candidate profile
            </Link>
            <Button ref={noteButton} type="button" variant="outline" aria-expanded={action === 'note'} onClick={() => setAction(action === 'note' ? undefined : 'note')}>
              <Pencil className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Add note
            </Button>
            <Button ref={shortlistButton} type="button" variant={match.shortlisted ? 'secondary' : 'default'} aria-expanded={action === 'shortlist'} onClick={() => setAction(action === 'shortlist' ? undefined : 'shortlist')}>
              {match.shortlisted ? <Check className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                : <Star className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />}
              {match.shortlisted ? 'Shortlisted' : 'Shortlist'}
            </Button>
          </div>}
        </div>
        {match && (
          <div className="workspace-summary">
            {match.score !== null && <span><strong className="tabular-nums" aria-label={scoreText(match.score)}>{match.score} / 100</strong> match score</span>}
            {match.criteria.length > 0 && <span>{match.criteria.filter(({ state }) => state === 'supported').length} / {match.criteria.length} criteria met</span>}
            {match.shortlisted && <WorkspaceStatus tone="good">Shortlisted</WorkspaceStatus>}
            {match.criteria_version != null && <span>Criteria version {match.criteria_version}</span>}
          </div>
        )}
        <p role="status" className={announcement || correctionStatus ? 'metadata mb-2' : 'sr-only'}>
          {[announcement, correctionStatus].filter(Boolean).join(' ')}
        </p>
      </header>
      {action && match && <ReviewEditor key={action} applicationId={applicationId} shortlisted={match.shortlisted} action={action}
        onSaved={() => {
          refresh();
          setAnnouncement(action === 'note' ? 'Note saved.' : 'Shortlist updated.');
          closeReview();
        }}
        onCancel={closeReview}
      />}
      {query.isPending && <p className="p-4" role="status">Loading match…</p>}
      {query.isError && (
        <div className="action-row workspace-section">
          <p className="feedback feedback-error" role="alert">This applicant match is unavailable.</p>
          <Button variant="outline" disabled={query.isFetching} onClick={() => query.refetch()}>Retry match</Button>
        </div>
      )}
      {match && (
        <>
          <div ref={tabs} role="tablist" aria-label="Match views" className="match-switch flex shrink-0 flex-wrap gap-4 border-b border-border px-4"
            onKeyDown={(event) => {
              if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
              event.preventDefault();
              const next = event.key === 'Home' ? 'match' : event.key === 'End' ? 'cv' : view === 'match' ? 'cv' : 'match';
              setView(next);
              document.getElementById(next === 'match' ? matchTab : cvTab)?.focus();
            }}>
            <button className="vacancy-tab" type="button" role="tab" id={matchTab} aria-selected={view === 'match'} data-active={view === 'match' || undefined} aria-controls={breakdownId} tabIndex={view === 'match' ? 0 : -1} onClick={() => setView('match')}>Match breakdown</button>
            <button className="vacancy-tab" type="button" role="tab" id={cvTab} aria-selected={view === 'cv'} data-active={view === 'cv' || undefined} aria-controls={cvId} tabIndex={view === 'cv' ? 0 : -1} onClick={() => setView('cv')}>Original CV</button>
          </div>
          <div className="match-panes">
            <section id={breakdownId} role="tabpanel" aria-labelledby={matchTab} className="match-pane" data-match-visible={view === 'match'}>
              <div className="match-pane-heading">
                <h2>Match breakdown</h2>
                {match.criteria.length > 0 && <span className="metadata">{match.criteria.length} criteria</span>}
              </div>
              {match.score === null && (
                <div className="workspace-section">
                  {match.criteria.length ? (
                    <>
                      <h3>Insufficient CV evidence</h3>
                      <p className="text-secondary">The CV did not provide enough evidence to assess any weighted criterion.</p>
                    </>
                  ) : <p className="text-secondary">No match result is available yet.</p>}
                </div>
              )}
              {match.criteria.length > 0 && <section aria-label="Assessment">
                <h3 className="sr-only">Assessment</h3>
                <ul className="divide-y divide-border">
                  {match.criteria.map((criterion) => (
                    <li key={criterion.criterion_id} className="match-evidence-item" data-selected={selected?.criterion === criterion.criterion_id || undefined}>
                      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                        <h4 className="min-w-0">{criterion.name}</h4>
                        <strong className="tabular-nums">{criterion.earned_points} / {criterion.maximum_points} points</strong>
                      </div>
                      <p className="text-secondary">{criterion.priority === 'mandatory' ? 'Required' : criterion.priority === 'preferred' ? 'Preferred' : 'Optional'} · {assessmentStates[criterion.state]}</p>
                      <p>{criterion.reason}</p>
                      {Array.isArray(criterion.facts?.unresolved_alternatives) && criterion.facts.unresolved_alternatives.length > 0 && (
                        <p className="metadata">
                          Unresolved alternatives: {(criterion.facts.unresolved_alternatives as string[]).join(', ')}
                        </p>
                      )}
                      {criterion.reason_code === 'semantic_only' && (
                        <p className="feedback feedback-warning inline-flex items-center gap-2">
                          <Info className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                          <span>Review the related passage to confirm this assessment.</span>
                        </p>
                      )}
                      {criterion.citations.length ? (
                        <ul className="grid gap-2">
                          {criterion.citations.map((citation) => {
                            const page = citationPage(citation);
                            return <li key={`${citation.block_id}:${citation.start}:${citation.end}`}>
                              <button type="button" className="match-citation row-action inline-flex items-start gap-1.5 text-left"
                                onClick={() => chooseCitation(criterion.criterion_id, citation)}>
                                <FileText className="mt-0.5 size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                                <span>{page ? `Page ${page}` : 'Open CV passage'} · “{citation.excerpt}”</span>
                                <ChevronRight className="mt-0.5 size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                              </button>
                            </li>;
                          })}
                        </ul>
                      ) : <p className="text-secondary">No supporting passage found</p>}
                      <details className="text-xs text-secondary">
                        <summary className="min-h-8">Evaluation details</summary>
                        <p>{criterion.reason_code}</p>
                        <p>{match.scoring_version} · {match.as_of_date}</p>
                      </details>
                    </li>
                  ))}
                </ul>
              </section>}
              <div className="workspace-section grid gap-4">
                {match.document && match.correction_profile_id && (
                  correcting ? <CVCorrection key={match.correction_profile_id} profileId={match.correction_profile_id} document={match.document}
                    onSaved={(profile) => { setCorrecting(false); setCorrectionId(profile.id); refresh(); }} onCancel={() => setCorrecting(false)} />
                    : <Button type="button" className="justify-self-start" variant="outline" onClick={() => setCorrecting(true)}>
                      <Pencil className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Correct extracted detail
                    </Button>
                )}
                <section aria-labelledby={`${id}-notes`} className="grid gap-2 border-t border-border pt-3 text-sm">
                  <h3 id={`${id}-notes`} className="font-semibold">Notes and shortlist history</h3>
                  {reviews.isPending && <p role="status" className="metadata">Loading review history…</p>}
                  {reviews.isError && (
                    <div className="action-row">
                      <p role="alert" className="feedback feedback-error">Review history could not be loaded.</p>
                      <Button variant="outline" disabled={reviews.isFetching} onClick={() => reviews.refetch()}>Retry history</Button>
                    </div>
                  )}
                  {reviews.data?.length === 0 && <p className="text-secondary">No review actions yet.</p>}
                  <ul className="grid gap-2">
                    {reviews.data?.map((review) => (
                      <li key={review.id} className="whitespace-pre-wrap">
                        {review.shortlisted !== null && <p className="font-medium">{review.shortlisted ? 'Shortlisted' : 'Removed from shortlist'}</p>}
                        {review.reason && <p>{review.reason}</p>}
                        {review.note && <p>{review.note}</p>}
                        <time className="text-xs text-secondary" dateTime={review.created_at}>{new Date(review.created_at).toLocaleString()}</time>
                      </li>
                    ))}
                  </ul>
                </section>
              </div>
            </section>
            <section ref={cvPanel} id={cvId} role="tabpanel" aria-labelledby={cvTab} tabIndex={-1}
              className="match-pane match-document" data-match-visible={view === 'cv'}>
              <h2 className={match.document ? 'sr-only' : 'match-pane-heading'}>Original CV</h2>
              {match.document ? <OriginalCV key={match.document.id} document={match.document} page={currentLocation?.page ?? 1}
                citation={selected?.citation} onPage={(page) => setLocation({ documentId: match.document?.id, page, selected })} />
                : <p className="workspace-section text-secondary">No CV uploaded.</p>}
            </section>
          </div>
        </>
      )}
    </WorkspaceDialog>
  );
}
