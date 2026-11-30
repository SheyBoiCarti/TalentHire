'use client';

import Link from 'next/link';
import { useDeferredValue, useRef, useState, type RefObject } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRight, Columns2, Ellipsis, X } from 'lucide-react';
import type { components } from '@api-types';
import { assessmentStates, MatchDialog, scoreText } from '@/components/match-dialog';
import { Button } from '@/components/ui/button';
import { cvError, cvFileTypes } from '@/components/upload-panel';
import { WorkspaceDialog } from '@/components/workspace-dialog';
import { WorkspaceAvatar, WorkspaceScore, WorkspaceSearch, WorkspaceStatus } from '@/components/workspace-ui';
import { request } from '@/lib/api';
import type { ApplicantFilter } from '@/lib/vacancy-location';

type RankingPage = components['schemas']['RankingPage'];
type Applicant = components['schemas']['RankedApplicant'];
type MatchDetail = components['schemas']['MatchDetail'];
type RankedCriterion = components['schemas']['RankedCriterion'];
type WorkerHealthRead = components['schemas']['WorkerHealthRead'];
type ReviewRead = components['schemas']['ReviewRead'];
type CompareApplicant = Pick<Applicant, 'application_id' | 'name'>;
type Mode = 'top' | 'all' | 'shortlist' | 'needs_file' | 'extraction_failed' | 'insufficient';

const PAGE_SIZE = 20;
const statusLabels: Record<Applicant['state'], string> = {
  ranked: 'Ranked',
  insufficient: 'Insufficient CV evidence',
  processing: 'Processing CV',
  needs_file: 'Needs a readable file',
  extraction_failed: 'Extraction failed',
  awaiting_criteria: 'Awaiting criteria',
  no_cv: 'No CV uploaded',
};

export function useRanking(vacancyId: string, mode: Mode, search: string, offset: number, enabled = true) {
  const query = new URLSearchParams({ mode, search, offset: String(offset), limit: String(PAGE_SIZE) });
  return useQuery({
    queryKey: ['ranking', vacancyId, mode, search, offset],
    queryFn: ({ signal }) => request<RankingPage>(`/vacancies/${vacancyId}/ranking?${query}`, { signal }),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => state.data?.in_progress ? 1500 : false,
  });
}

export function RankingProgress({ ranking, showVersion = true }: { ranking: RankingPage; showVersion?: boolean }) {
  const { counts } = ranking;
  const hasDisplayedVersion = ranking.displayed_criteria != null;
  const versionUpdating = hasDisplayedVersion && ranking.active_criteria != null && ranking.displayed_criteria !== ranking.active_criteria;
  const processing = ranking.in_progress || counts.processing > 0;
  const workerHealth = useQuery({
    queryKey: ['worker-health'],
    queryFn: ({ signal }) => request<WorkerHealthRead>('/health/worker', { signal }),
    enabled: processing,
    refetchInterval: processing ? 5000 : false,
  });
  const extractionFailedCount = counts.extraction_failed ?? 0;
  return (
    <div className="grid gap-2 text-secondary">
      <p role="status" className="flex flex-wrap gap-x-4 gap-y-1 tabular-nums" aria-label="CV processing counts">
        <span><strong>{counts.ranked}</strong> ranked</span>
        <span><strong>{counts.processing}</strong> processing</span>
        <span><strong>{counts.needs_file}</strong> need a readable file</span>
        {extractionFailedCount > 0 && <span><strong>{extractionFailedCount}</strong> failed extraction</span>}
        {counts.insufficient > 0 && <span><strong>{counts.insufficient}</strong> with insufficient evidence</span>}
        {counts.awaiting_criteria > 0 && <span><strong>{counts.awaiting_criteria}</strong> awaiting criteria</span>}
        {counts.no_cv > 0 && <span><strong>{counts.no_cv}</strong> without a CV</span>}
      </p>
      {(ranking.in_progress || versionUpdating || (showVersion && ranking.active_criteria != null)) && (
      <div role="status" className="metadata">
        {ranking.in_progress && <p><strong>Ranking in progress.</strong> {hasDisplayedVersion
          ? 'Listed scores come from the latest published results.'
          : 'Positions can change as work finishes.'}</p>}
        {showVersion && hasDisplayedVersion && <p>Showing results for criteria version {ranking.displayed_criteria}.</p>}
        {showVersion && !hasDisplayedVersion && ranking.active_criteria != null && <p>Active criteria version {ranking.active_criteria}.</p>}
        {versionUpdating && <p>Version {ranking.active_criteria} is active. Its results will appear together when ready.</p>}
      </div>
      )}
      {processing && workerHealth.data?.worker === 'unavailable' && (
        <p role="status" className="feedback feedback-warning">
          Background worker is currently unavailable
          {workerHealth.data.oldest_queued_age_seconds != null
            ? ` (oldest queued job waiting ${workerHealth.data.oldest_queued_age_seconds}s)`
            : ''}
          . Uploaded CVs and rankings are retained and will finish automatically once the worker recovers — no resubmission needed.
        </p>
      )}
    </div>
  );
}

function ShortlistRationale({ applicant }: { applicant: Applicant }) {
  const rationale = useQuery({
    queryKey: ['reviews', applicant.application_id],
    queryFn: ({ signal }) => request<ReviewRead[]>(`/applications/${applicant.application_id}/reviews`, { signal }),
    select: (reviews) => {
      const decision = reviews.findLast((review) => review.shortlisted !== null);
      return decision?.shortlisted ? decision.reason : undefined;
    },
  });

  return (
    <>
      <p className="whitespace-pre-wrap">{rationale.isPending ? 'Loading…' : rationale.isError ? 'Rationale unavailable' : rationale.data || '—'}</p>
      {applicant.latest_note && <p className="metadata mt-1 whitespace-pre-wrap">Note: {applicant.latest_note}</p>}
    </>
  );
}

function FileRecovery({ replacement, retry, allowReplace = true, onChanged }: {
  replacement: string;
  retry?: string;
  allowReplace?: boolean;
  onChanged: () => void;
}) {
  const [file, setFile] = useState<File>();
  const mutation = useMutation({
    mutationFn: (action: 'retry' | 'replace') => {
      if (action === 'retry' && retry) return request(retry, { method: 'POST' });
      if (!file) throw new Error('Choose a readable replacement CV.');
      const body = new FormData();
      body.append('files', file);
      return request(replacement, { method: 'POST', body });
    },
    onSuccess: onChanged,
  });
  return (
    <div className="grid gap-2">
      {retry && <Button type="button" variant="outline" className="justify-self-start" disabled={mutation.isPending} onClick={() => mutation.mutate('retry')}>Retry CV</Button>}
      {allowReplace && (
        <details>
          <summary className="min-h-8 font-medium text-primary">Replace CV</summary>
          <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(event) => { event.preventDefault(); if (file && !mutation.isPending) mutation.mutate('replace'); }}>
            <input aria-label="Replacement CV" type="file" accept={cvFileTypes} className="cv-file-input min-w-0 max-w-full" onChange={(event) => setFile(event.target.files?.[0])} />
            <Button type="submit" disabled={!file || mutation.isPending}>Upload replacement</Button>
          </form>
        </details>
      )}
      {mutation.isError && <p role="alert" className="text-sm text-danger">{mutation.error.message}</p>}
    </div>
  );
}

function ComparisonAssessment({ criterion }: { criterion: RankedCriterion }) {
  return (
    <details className="comparison-assessment">
      <summary className="tabular-nums" title={assessmentStates[criterion.state]}>{criterion.earned_points} / {criterion.maximum_points}</summary>
      <div className="mt-2 grid gap-1">
        <p className="font-medium">{assessmentStates[criterion.state]}</p>
        <p>{criterion.reason}</p>
        {criterion.citations[0] && <blockquote className="border-l-2 border-control pl-2 text-secondary">{criterion.citations[0].excerpt}</blockquote>}
      </div>
    </details>
  );
}

function CompareDialog({ vacancyId, applicants, onClose }: {
  vacancyId: string;
  applicants: CompareApplicant[];
  onClose: () => void;
}) {
  const matches = useQueries({ queries: applicants.map(({ application_id }) => ({
    queryKey: ['match', vacancyId, application_id],
    queryFn: () => request<MatchDetail>(`/vacancies/${vacancyId}/applications/${application_id}/match`),
  })) });
  const versions = new Set<string>();
  const criteria = new Map<string, string>();
  const columns = applicants.map((applicant, index) => {
    const query = matches[index];
    const match = query.data;
    const assessments = new Map<string, RankedCriterion>();
    if (match) {
      versions.add(`${match.criteria_version}:${match.scoring_version}`);
      for (const criterion of match.criteria) {
        assessments.set(criterion.criterion_id, criterion);
        if (!criteria.has(criterion.criterion_id)) criteria.set(criterion.criterion_id, criterion.name);
      }
    }
    return { applicant, query, match, assessments };
  });

  return (
    <WorkspaceDialog label="Compare applicants" onClose={onClose} fullHeightOnPhone>
      <div className="section-header mb-0 border-b border-border px-[22px] py-[18px]">
        <Dialog.Title className="text-[17px] font-semibold">Compare applicants</Dialog.Title>
        <Dialog.Close render={<Button variant="ghost" size="icon-sm" aria-label="Close" />}><X className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /></Dialog.Close>
      </div>
      <div className="min-h-0 overflow-y-auto p-[22px] [overflow-wrap:anywhere]">
        {matches.some((match) => match.isPending) && <p className="workspace-section" role="status">Loading matches…</p>}
        {columns.filter(({ query }) => query.isError).map(({ applicant, query }) => (
          <div key={applicant.application_id} className="workspace-section action-row">
            <p role="alert" className="feedback feedback-error">The match for {applicant.name} could not be loaded.</p>
            <Button variant="outline" disabled={query.isFetching} onClick={() => query.refetch()}>Retry {applicant.name}</Button>
          </div>
        ))}
        {versions.size > 1 ? (
          <div className="m-4 flex flex-wrap items-center gap-3">
            <p className="feedback feedback-warning" role="status">
              Ranking results changed while loading this comparison. Refresh to compare the current results.
            </p>
            <Button
              variant="outline"
              size="sm"
              disabled={matches.some((m) => m.isFetching)}
              onClick={() => matches.forEach((m) => void m.refetch())}
            >
              Refresh comparison
            </Button>
          </div>
        ) : (
          <div className="workspace-table-wrap">
            <table role="table" aria-label="Criterion comparison" className="workspace-table stacked-table comparison-table">
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" scope="col">Criterion</th>
                  {columns.map(({ applicant, match }) => (
                    <th role="columnheader" scope="col" key={applicant.application_id}>{match?.name ?? applicant.name}</th>
                  ))}
                </tr>
              </thead>
              <tbody role="rowgroup">
                <tr role="row">
                  <th role="rowheader" scope="row">Match score</th>
                  {columns.map(({ applicant, query, match }) => (
                    <td role="cell" className="tabular-nums" key={applicant.application_id}>
                      <p className="cell-label" aria-hidden="true">{match?.name ?? applicant.name}</p>
                      {match?.score != null ? <WorkspaceScore score={match.score} />
                        : query.isPending ? 'Loading…'
                        : !match ? 'Match unavailable'
                        : match.criteria.length ? 'Insufficient CV evidence' : 'No match result yet'}
                    </td>
                  ))}
                </tr>
                {Array.from(criteria, ([id, name]) => (
                  <tr role="row" key={id}>
                    <th role="rowheader" scope="row">{name}</th>
                    {columns.map(({ applicant, match, query, assessments }) => {
                      const criterion = assessments.get(id);
                      return (
                        <td role="cell" key={applicant.application_id}>
                          <p className="cell-label" aria-hidden="true">{match?.name ?? applicant.name}</p>
                          {criterion ? <ComparisonAssessment criterion={criterion} />
                            : <p className="text-secondary">{query.isPending ? 'Loading…' : !match ? 'Match unavailable' : 'Criterion unavailable'}</p>}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div className="flex justify-end border-t border-border px-[22px] py-[15px]">
        <Dialog.Close render={<Button />}>Done</Dialog.Close>
      </div>
    </WorkspaceDialog>
  );
}

export function RankingWorkspace({
  vacancyId,
  vacancyTitle,
  closed,
  enabled = true,
  shortlist = false,
  initialFilter,
  onClearFilter,
  directApplicationId,
  onCloseDirectApplication,
  applicantsHeadingRef,
  onSetCriteria,
  onOpenApplicants,
}: {
  vacancyId: string;
  vacancyTitle: string;
  closed: boolean;
  enabled?: boolean;
  shortlist?: boolean;
  initialFilter?: ApplicantFilter;
  onClearFilter?: () => void;
  directApplicationId?: string;
  onCloseDirectApplication?: () => void;
  applicantsHeadingRef?: RefObject<HTMLHeadingElement | null>;
  onSetCriteria?: () => void;
  onOpenApplicants?: () => void;
}) {
  const [mode, setMode] = useState<Mode>(
    shortlist ? 'shortlist' : initialFilter ?? 'top',
  );
  const [search, setSearch] = useState('');
  const querySearch = useDeferredValue(search.trim());
  const [offset, setOffset] = useState(0);
  const [prevInitialFilter, setPrevInitialFilter] = useState(initialFilter);
  if (!shortlist && initialFilter !== prevInitialFilter) {
    setPrevInitialFilter(initialFilter);
    if (initialFilter) {
      setMode(initialFilter);
      setOffset(0);
      setSearch('');
    } else if (mode === prevInitialFilter) {
      setMode('top');
      setOffset(0);
      setSearch('');
    }
  }
  const [selected, setSelected] = useState<CompareApplicant[]>([]);
  const [comparing, setComparing] = useState(false);
  const [openMatch, setOpenMatch] = useState<string>();
  const [removing, setRemoving] = useState<Applicant>();
  const [removed, setRemoved] = useState<Applicant>();
  const tableRef = useRef<HTMLTableElement>(null);
  const queryClient = useQueryClient();
  const effectiveMode = mode === 'top' && querySearch ? 'all' : mode;
  const query = useRanking(vacancyId, effectiveMode, querySearch, offset, enabled);
  const result = query.data;
  const activeMatchId = openMatch ?? (!shortlist ? directApplicationId : undefined);
  const applicantCount = result
    ? result.counts.ranked + result.counts.insufficient + result.counts.processing + result.counts.needs_file + (result.counts.extraction_failed ?? 0) + result.counts.awaiting_criteria + result.counts.no_cv
    : 0;
  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['match', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['upload-history', vacancyId] });
  };
  const remove = useMutation({
    mutationFn: (applicant: Applicant) => request(`/vacancies/${vacancyId}/applications/${applicant.application_id}`, { method: 'DELETE' }),
    onSuccess: (_, applicant) => {
      setSelected((previous) => previous.filter(({ application_id }) => application_id !== applicant.application_id));
      setRemoving(undefined);
      setRemoved(applicant);
      setOffset(0);
      void queryClient.invalidateQueries({ queryKey: ['candidate-links', applicant.candidate_id] });
      invalidate();
    },
  });

  function changeMode(next: Mode) {
    setOffset(0);
    setSearch('');
    setMode(next);
    if (initialFilter && next !== initialFilter) onClearFilter?.();
  }

  return (
    <section aria-label={shortlist ? 'Shortlist' : 'Applicant ranking'}>
      <div className="grid gap-3">
        {removed && (
          <p role="status" className="feedback feedback-success">
            Removed {removed.name} from this vacancy.{' '}
            <Link className="text-link" href={`/candidates/${removed.candidate_id}`}>Open candidate profile</Link>
          </p>
        )}
        {!shortlist && result?.active_criteria === null && !closed && (
          <Button type="button" className="justify-self-start" onClick={onSetCriteria}>Set criteria to start ranking</Button>
        )}
        <div className="workspace-toolbar mb-0">
          {shortlist && <h2>Shortlisted applicants</h2>}
          {!shortlist && (
            <div role="group" className="workspace-segment" aria-label="Applicant filters">
              <Button variant={mode === 'top' ? 'secondary' : 'outline'} aria-pressed={mode === 'top'} onClick={() => changeMode('top')}>Top matches</Button>
              <Button variant={mode === 'all' ? 'secondary' : 'outline'} aria-pressed={mode === 'all'} onClick={() => changeMode('all')}>View all applicants</Button>
              {result && (result.counts.insufficient > 0 || mode === 'insufficient') && (
                <Button variant={mode === 'insufficient' ? 'secondary' : 'outline'} aria-pressed={mode === 'insufficient'} onClick={() => changeMode('insufficient')}>Insufficient evidence</Button>
              )}
              {result && (result.counts.needs_file > 0 || mode === 'needs_file') && (
                <Button variant={mode === 'needs_file' ? 'secondary' : 'outline'} aria-pressed={mode === 'needs_file'} onClick={() => changeMode('needs_file')}>Needs a readable file</Button>
              )}
              {result && ((result.counts.extraction_failed ?? 0) > 0 || mode === 'extraction_failed') && (
                <Button variant={mode === 'extraction_failed' ? 'secondary' : 'outline'} aria-pressed={mode === 'extraction_failed'} onClick={() => changeMode('extraction_failed')}>Extraction failed</Button>
              )}
            </div>
          )}
          <WorkspaceSearch label={shortlist ? 'Search shortlist' : 'Search applicants'} maxLength={200} value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} />
        </div>
        <div className="workspace-toolbar">
          <p className="metadata">
            {!shortlist && result?.displayed_criteria != null && `Ranked against criteria · Version ${result.displayed_criteria}`}
          </p>
          <div className="action-row">
            {selected.length > 0 && (
              <>
                <p className="metadata tabular-nums" role="status">{selected.length} of 3 selected</p>
                <Button variant="ghost" onClick={() => setSelected([])}>Clear selection</Button>
              </>
            )}
            <Button variant="outline" disabled={selected.length < 2} onClick={() => setComparing(true)}>
              <Columns2 className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
              Compare{selected.length > 0 && <span aria-hidden="true">({selected.length})</span>}
            </Button>
          </div>
        </div>
        {result && (query.isPlaceholderData || (!result.in_progress && query.isFetching)) && (
          <p role="status" className="metadata">Updating results…</p>
        )}
        {query.isPending && <p role="status">Loading {shortlist ? 'shortlisted applicants' : 'applicants'}…</p>}
        {query.isError && (
          <div className="action-row">
            <p role="alert" className="feedback feedback-error">Applicants could not be loaded.</p>
            <Button variant="outline" disabled={query.isFetching} onClick={() => query.refetch()}>Try again</Button>
          </div>
        )}
        {!query.isPlaceholderData && result && result.applicants.length === 0 && result.rejected_uploads.length === 0 && (
          <div className="grid justify-items-start gap-2 pb-3 text-secondary">
            {querySearch ? <p>No applicants match this search.</p>
              : shortlist ? (
                <>
                  <p>No shortlisted candidates yet.</p>
                  <p>Open a candidate’s match to add them to the shortlist.</p>
                  <Button variant="outline" onClick={onOpenApplicants}>Go to Applicants</Button>
                </>
              )
              : applicantCount === 0 ? <p>No applicants yet. Upload CVs or add a candidate manually.</p>
              : effectiveMode === 'top' ? <p>No ranked matches yet.</p>
              : <p>No applicants in this view.</p>}
          </div>
        )}
      </div>
      {!!result?.applicants.length && (
        <div className="workspace-table-wrap">
          <table ref={tableRef} aria-label={shortlist ? 'Shortlisted applicants' : 'Applicant matches'} role="table" className={`workspace-table stacked-table applicant-table ${shortlist ? 'shortlist-table' : ''}`}>
            <thead role="rowgroup">
              <tr role="row">
                <th role="columnheader" scope="col"><span className="sr-only">Select for comparison</span></th>
                {!shortlist && <th role="columnheader" scope="col" className="rank-column">Rank</th>}
                <th role="columnheader" scope="col">Candidate</th>
                <th role="columnheader" scope="col" className="score-column">Match / 100</th>
                {shortlist ? <th role="columnheader" scope="col" className="rationale-column">Reviewer rationale</th> : (
                  <>
                    <th role="columnheader" scope="col" className="gaps-column">Required gaps</th>
                    <th role="columnheader" scope="col" className="review-column">Review status</th>
                  </>
                )}
                <th role="columnheader" scope="col" className="actions-column"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {result.applicants.map((applicant) => {
                const chosen = selected.some(({ application_id }) => application_id === applicant.application_id);
                const base = `/vacancies/${vacancyId}/applications/${applicant.application_id}`;
                return (
                  <tr role="row" key={applicant.application_id}>
                    <td role="cell" className="applicant-select">
                      <label className="row-check">
                        <input type="checkbox" aria-label={`Compare ${applicant.name}`} checked={chosen} disabled={!chosen && selected.length >= 3}
                          onChange={() => setSelected((previous) => chosen ? previous.filter(({ application_id }) => application_id !== applicant.application_id) : [...previous, { application_id: applicant.application_id, name: applicant.name }])} />
                      </label>
                    </td>
                    {!shortlist && (
                      <td role="cell" className="applicant-rank text-secondary tabular-nums">
                        <span className="cell-label" aria-hidden="true">Rank</span>
                        {applicant.rank ?? '—'}
                      </td>
                    )}
                    <td role="cell" className="applicant-name">
                      <div className="flex items-center gap-[9px]">
                        <WorkspaceAvatar name={applicant.name} />
                        <div className="min-w-0">
                          <button type="button" data-application-id={applicant.application_id} className="row-action text-link text-left font-semibold" onClick={() => setOpenMatch(applicant.application_id)}>
                            {applicant.name}
                          </button>
                          {applicant.filename && <p className="text-[11px] text-secondary">{applicant.filename}</p>}
                        </div>
                      </div>
                    </td>
                    <td role="cell" className="applicant-score">
                      <span className="cell-label" aria-hidden="true">Match score</span>
                      {applicant.score !== null ? (
                        <WorkspaceScore score={applicant.score}>
                          <button type="button" className="row-action text-link text-left text-foreground font-semibold tabular-nums"
                            aria-label={`${scoreText(applicant.score)} · Match score for ${applicant.name}`} onClick={() => setOpenMatch(applicant.application_id)}>
                            <span aria-hidden="true">{applicant.score}</span>
                            <span className="sr-only">{scoreText(applicant.score)}</span>
                          </button>
                        </WorkspaceScore>
                      ) : <span aria-label="No score">—</span>}
                    </td>
                    <td role="cell" className="applicant-gaps">
                      <span className="cell-label" aria-hidden="true">{shortlist ? 'Reviewer rationale' : 'Required gaps'}</span>
                      {shortlist ? <ShortlistRationale applicant={applicant} /> :
                        applicant.required_gaps.length ? <span>{applicant.required_gaps.join(', ')}</span> : <span className="text-secondary">—</span>}
                    </td>
                    {!shortlist && (
                      <td role="cell" className="applicant-status">
                        <span className="cell-label" aria-hidden="true">Review status</span>
                        <WorkspaceStatus tone={applicant.shortlisted ? 'good' : applicant.state === 'ranked' ? undefined : 'warning'}>
                          {applicant.shortlisted ? 'Shortlisted' : applicant.state === 'ranked' ? 'Ready for review' : applicant.state === 'processing' && applicant.score !== null ? 'Updating rank' : statusLabels[applicant.state]}
                        </WorkspaceStatus>
                        {applicant.shortlisted && applicant.state !== 'ranked' && <p className="metadata">{statusLabels[applicant.state]}</p>}
                        {(applicant.state === 'needs_file' || applicant.state === 'extraction_failed') && <p className="metadata">{cvError(applicant.error)}</p>}
                        {applicant.state === 'extraction_failed' && <Link className="metadata text-link" href="/settings#language-model">Open AI settings</Link>}
                      </td>
                    )}
                    <td role="cell" className="applicant-actions">
                      <div className="applicant-row-controls">
                      <Button variant="ghost" size="sm" type="button" aria-label={`Review ${applicant.name}`} onClick={() => setOpenMatch(applicant.application_id)}>
                        <ArrowRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Review
                      </Button>
                      <details className="text-secondary">
                        <summary className="applicant-menu" aria-label="Applicant actions" title="Applicant actions">
                          <Ellipsis className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                        </summary>
                        <div className="grid gap-1 pt-2">
                          <Link className="row-action text-link" href={`/candidates/${applicant.candidate_id}?vacancy_id=${vacancyId}&application=${applicant.application_id}`}>Candidate profile</Link>
                          <button type="button" className="row-action text-left text-danger underline" onClick={() => { remove.reset(); setRemoving(applicant); }}>Remove from this vacancy</button>
                          {applicant.job_id && <details className="metadata">
                            <summary>Processing details</summary>
                            <p>Job ID {applicant.job_id}</p>
                            {applicant.error && <p>{applicant.error}</p>}
                            {result.scoring_version && <p>{result.scoring_version}</p>}
                          </details>}
                          {!closed && (applicant.state === 'needs_file' || applicant.state === 'no_cv' || applicant.state === 'extraction_failed') && (
                            <FileRecovery
                              replacement={`${base}/cv`}
                              retry={applicant.filename ? `${base}/cv/retry` : undefined}
                              allowReplace={applicant.state !== 'extraction_failed'}
                              onChanged={invalidate}
                            />
                          )}
                        </div>
                      </details>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {!shortlist && result && <div className="mt-3"><RankingProgress ranking={result} showVersion={result.displayed_criteria == null} /></div>}
      {!!result?.rejected_uploads.length && (
        <section className="workspace-section grid gap-2 border-t border-border" aria-label="Rejected uploads">
          <h3>Rejected uploads</h3>
          <ul className="divide-y divide-border">
            {result.rejected_uploads.map((file) => (
              <li key={`${file.batch_id}:${file.ordinal}`}>
                <article className="grid gap-2 py-2">
                  <h4>{file.filename}</h4>
                  <p className="text-sm font-medium text-danger">{cvError(file.error)}</p>
                  {!closed && <FileRecovery replacement={`/vacancies/${vacancyId}/uploads/${file.batch_id}/${file.ordinal}/replacement`} onChanged={invalidate} />}
                </article>
              </li>
            ))}
          </ul>
        </section>
      )}
      {result && effectiveMode !== 'top' && (result.total_matching > PAGE_SIZE || offset > 0) && (
        <nav className="action-row workspace-section justify-end border-t border-border tabular-nums" aria-label="Applicant pages">
          <Button variant="outline" disabled={offset === 0 || query.isPlaceholderData} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
          <span>{result.total_matching ? `${Math.min(offset + 1, result.total_matching)}–${Math.min(offset + PAGE_SIZE, result.total_matching)} of ${result.total_matching}` : '0 applicants'}</span>
          <Button variant="outline" disabled={offset + PAGE_SIZE >= result.total_matching || query.isPlaceholderData} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
        </nav>
      )}
      {result && effectiveMode === 'top' && result.total_matching > PAGE_SIZE && (
        <p className="workspace-section metadata border-t border-border">Showing the top {Math.min(PAGE_SIZE, result.total_matching)} of {result.total_matching} ranked applicants.</p>
      )}
      {activeMatchId && (
        <MatchDialog
          key={activeMatchId}
          vacancyId={vacancyId}
          vacancyTitle={vacancyTitle}
          applicationId={activeMatchId}
          onClose={() => {
            if (openMatch) {
              setOpenMatch(undefined);
              return;
            }
            if (directApplicationId) {
              const targetId = directApplicationId;
              onCloseDirectApplication?.();
              requestAnimationFrame(() => {
                const rowButton = tableRef.current?.querySelector<HTMLElement>(`[data-application-id="${targetId}"]`);
                (rowButton ?? applicantsHeadingRef?.current)?.focus();
              });
            }
          }}
        />
      )}
      {comparing && <CompareDialog vacancyId={vacancyId} applicants={selected} onClose={() => setComparing(false)} />}
      {removing && (
        <WorkspaceDialog label="Remove from this vacancy" onClose={() => setRemoving(undefined)} dismissible={!remove.isPending} size="max-w-md">
          <div className="grid gap-3 p-5">
            <Dialog.Title className="text-lg font-semibold">Remove {removing.name} from this vacancy?</Dialog.Title>
            <p className="text-sm">Their candidate profile, CV and other applications will remain available.</p>
            {remove.isError && <p role="alert">{remove.error.message}</p>}
            <div className="flex flex-wrap gap-2">
              <Dialog.Close render={<Button variant="outline" disabled={remove.isPending} />}>Cancel</Dialog.Close>
              <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate(removing)}>Remove from this vacancy</Button>
            </div>
          </div>
        </WorkspaceDialog>
      )}
    </section>
  );
}
