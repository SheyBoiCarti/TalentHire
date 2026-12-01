'use client';

import Link from 'next/link';
import { useDeferredValue, useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRight, Columns2, Ellipsis, Upload } from 'lucide-react';
import type { components } from '@api-types';
import { assessmentStates, MatchDialog, scoreText } from '@/components/match-dialog';
import { Button } from '@/components/ui/button';
import { cvError, cvFileTypes } from '@/components/upload-panel';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';
import { WorkspaceAvatar, WorkspaceScore, WorkspaceSearch, WorkspaceStatus } from '@/components/workspace-ui';
import { request } from '@/lib/api';
import { requestAllRanking } from '@/lib/dashboard';
import type { ApplicantFilter } from '@/lib/vacancy-location';

type RankingPage = components['schemas']['RankingPage'];
type Applicant = components['schemas']['RankedApplicant'];
type MatchDetail = components['schemas']['MatchDetail'];
type RankedCriterion = components['schemas']['RankedCriterion'];
type WorkerHealthRead = components['schemas']['WorkerHealthRead'];
type ReviewRead = components['schemas']['ReviewRead'];
type CompareApplicant = Pick<Applicant, 'application_id' | 'name'>;
type Mode = 'top' | 'all' | 'shortlist' | 'no_cv' | 'needs_file' | 'extraction_failed' | 'insufficient';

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

export function useRanking(
  vacancyId: string,
  mode: Exclude<Mode, 'no_cv'>,
  search: string,
  offset: number,
  enabled = true,
  limit = PAGE_SIZE,
) {
  const query = new URLSearchParams({ mode, search, offset: String(offset), limit: String(limit) });
  return useQuery({
    queryKey: ['ranking', vacancyId, mode, search, offset, limit],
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
  const demoRejectedOnly =
    ranking.rejected_uploads.length > 0 &&
    ranking.rejected_uploads.every((file) => file.error === 'demo_file_not_allowed') &&
    ranking.applicants.every((applicant) => applicant.state !== 'needs_file');
  return (
    <div className="grid gap-2 text-secondary">
      <p role="status" className="flex flex-wrap gap-x-4 gap-y-1 tabular-nums" aria-label="CV processing counts">
        <span><strong>{counts.ranked}</strong> ranked</span>
        <span><strong>{counts.processing}</strong> processing</span>
        <span>
          <strong>{counts.needs_file}</strong>{' '}
          {demoRejectedOnly ? 'rejected in demo mode' : 'need a readable file'}
        </span>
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

function ApplicantCvDialog({
  vacancyId,
  applicant,
  onClose,
  onUploaded,
}: {
  vacancyId: string;
  applicant: Applicant;
  onClose: () => void;
  onUploaded: () => void;
}) {
  const [file, setFile] = useState<File>();
  const isAdd = applicant.state === 'no_cv';
  const mutation = useMutation({
    mutationFn: () => {
      if (!file) throw new Error('Choose a PDF or DOCX CV file.');
      const body = new FormData();
      body.append('files', file);
      return request(`/vacancies/${vacancyId}/applications/${applicant.application_id}/cv`, {
        method: 'POST',
        body,
      });
    },
    onSuccess: () => {
      onUploaded();
      onClose();
    },
  });

  return (
    <WorkspaceDialog
      label={isAdd ? `Add CV for ${applicant.name}` : `Replace CV for ${applicant.name}`}
      size="max-w-md"
      dismissible={!mutation.isPending}
      onClose={onClose}
    >
      <WorkspaceDialogHeader
        title={isAdd ? 'Add CV' : 'Replace CV'}
        description={`Upload a PDF or DOCX CV for ${applicant.name}.`}
        disabled={mutation.isPending}
      />
      <form
        className="flex min-h-0 flex-1 flex-col"
        onSubmit={(event) => {
          event.preventDefault();
          if (file && !mutation.isPending) mutation.mutate();
        }}
      >
        <div className="grid gap-3 px-[22px] py-5">
          <div className="grid gap-1.5">
            <label htmlFor="applicant-cv-file" className="field-label">CV file</label>
            <input
              id="applicant-cv-file"
              aria-label="CV file"
              type="file"
              accept={cvFileTypes}
              disabled={mutation.isPending}
              className="cv-file-input min-w-0 max-w-full"
              onChange={(event) => setFile(event.target.files?.[0])}
            />
            <p className="metadata">PDF or DOCX · up to 10 MiB and 20 PDF pages.</p>
          </div>
          {mutation.isError && <p role="alert" className="feedback feedback-error">{mutation.error.message}</p>}
        </div>
        <WorkspaceDialogFooter>
          <Dialog.Close render={<Button type="button" variant="outline" disabled={mutation.isPending} />}>
            Cancel
          </Dialog.Close>
          <Button type="submit" disabled={!file || mutation.isPending}>
            <Upload className="size-4" strokeWidth={1.65} aria-hidden="true" />
            {mutation.isPending ? 'Uploading…' : isAdd ? 'Upload CV' : 'Upload replacement'}
          </Button>
        </WorkspaceDialogFooter>
      </form>
    </WorkspaceDialog>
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

function CompareDialog({ vacancyId, criteriaVersion, applicants, onClose }: {
  vacancyId: string;
  criteriaVersion?: number | null;
  applicants: CompareApplicant[];
  onClose: () => void;
}) {
  const matches = useQueries({ queries: applicants.map(({ application_id }) => ({
    queryKey: ['match', vacancyId, application_id, criteriaVersion ?? 'latest'],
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
      <WorkspaceDialogHeader title="Compare applicants" />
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
      <WorkspaceDialogFooter>
        <Dialog.Close render={<Button />}>Done</Dialog.Close>
      </WorkspaceDialogFooter>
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
  onOpenDirectApplication,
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
  onOpenDirectApplication?: (applicationId: string) => void;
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
  const [openMenuId, setOpenMenuId] = useState<string>();
  const [cvUploadApplicant, setCvUploadApplicant] = useState<Applicant>();
  const tableRef = useRef<HTMLTableElement>(null);
  const menuContainerRef = useRef<HTMLDivElement>(null);
  const queryClient = useQueryClient();

  const isNoCvMode = !shortlist && mode === 'no_cv';
  const effectiveBackendMode: Exclude<Mode, 'no_cv'> =
    isNoCvMode ? 'all' : mode === 'top' && querySearch ? 'all' : (mode as Exclude<Mode, 'no_cv'>);

  const pagedQuery = useRanking(vacancyId, effectiveBackendMode, querySearch, offset, enabled && !isNoCvMode, PAGE_SIZE);
  const noCvQuery = useQuery({
    queryKey: ['ranking', vacancyId, 'no_cv', querySearch],
    queryFn: ({ signal }) => requestAllRanking(vacancyId, querySearch, signal),
    enabled: enabled && isNoCvMode,
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => state.data?.in_progress ? 1500 : false,
  });
  const query = isNoCvMode ? noCvQuery : pagedQuery;
  const result = query.data;

  const visibleApplicants = useMemo(() => {
    if (!result) return [];
    if (!isNoCvMode) return result.applicants;
    const onlyNoCv = result.applicants.filter((applicant) => applicant.state === 'no_cv');
    return onlyNoCv.slice(offset, offset + PAGE_SIZE);
  }, [isNoCvMode, offset, result]);

  const totalMatching = useMemo(() => {
    if (!result) return 0;
    if (!isNoCvMode) return result.total_matching;
    return result.applicants.filter((applicant) => applicant.state === 'no_cv').length;
  }, [isNoCvMode, result]);

  // Fetch MatchDetail for visible scored/evaluated rows on Applicants to display Criteria met
  const matchQueries = useQueries({
    queries: !shortlist && enabled
      ? visibleApplicants.map((applicant) => {
          const hasMatch = applicant.score !== null || applicant.state === 'ranked' || applicant.state === 'insufficient';
          return {
            queryKey: ['match', vacancyId, applicant.application_id, result?.displayed_criteria ?? 'latest'],
            queryFn: ({ signal }: { signal: AbortSignal }) =>
              request<MatchDetail>(`/vacancies/${vacancyId}/applications/${applicant.application_id}/match`, { signal }),
            enabled: hasMatch,
            staleTime: 30_000,
          };
        })
      : [],
  });

  useEffect(() => {
    if (!openMenuId) return;
    function handlePointerDown(event: PointerEvent) {
      if (!menuContainerRef.current?.contains(event.target as Node)) {
        setOpenMenuId(undefined);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.stopPropagation();
        const trigger = menuContainerRef.current?.querySelector<HTMLElement>('.applicant-menu');
        setOpenMenuId(undefined);
        requestAnimationFrame(() => trigger?.focus());
      }
    }
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [openMenuId]);

  const displayedCriteria = result?.displayed_criteria;
  useEffect(() => {
    if (displayedCriteria != null) {
      void queryClient.invalidateQueries({ queryKey: ['match', vacancyId] });
    }
  }, [displayedCriteria, queryClient, vacancyId]);

  const activeMatchId = directApplicationId ?? openMatch;
  const applicantCount = result
    ? result.counts.ranked + result.counts.insufficient + result.counts.processing + result.counts.needs_file + (result.counts.extraction_failed ?? 0) + result.counts.awaiting_criteria + result.counts.no_cv
    : 0;

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['match', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['upload-history', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['vacancy-applicant-counts'] });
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
    setOpenMenuId(undefined);
    if (initialFilter && next !== initialFilter) onClearFilter?.();
  }

  function openMatchReview(applicationId: string) {
    setOpenMenuId(undefined);
    if (onOpenDirectApplication) {
      onOpenDirectApplication(applicationId);
    } else {
      setOpenMatch(applicationId);
    }
  }

  const demoRejectedUploads = result?.rejected_uploads.filter((file) => file.error === 'demo_file_not_allowed') ?? [];
  const unreadableRejectedUploads = result?.rejected_uploads.filter((file) => file.error !== 'demo_file_not_allowed') ?? [];

  const hasSecondToolbarMetadata = !shortlist && result?.displayed_criteria != null;
  const compareControls = (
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
  );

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
        <div className={`workspace-toolbar ${hasSecondToolbarMetadata ? 'mb-0' : ''}`}>
          {shortlist && <h2>Shortlisted applicants</h2>}
          {!shortlist && (
            <div role="group" className="workspace-segment" aria-label="Applicant filters">
              <Button variant={mode === 'top' ? 'secondary' : 'outline'} aria-pressed={mode === 'top'} onClick={() => changeMode('top')}>Top matches</Button>
              <Button variant={mode === 'all' ? 'secondary' : 'outline'} aria-pressed={mode === 'all'} onClick={() => changeMode('all')}>View all applicants</Button>
              <Button variant={mode === 'no_cv' ? 'secondary' : 'outline'} aria-pressed={mode === 'no_cv'} onClick={() => changeMode('no_cv')}>Needs a CV</Button>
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
          <div className="action-row">
            <WorkspaceSearch label={shortlist ? 'Search shortlist' : 'Search applicants'} maxLength={200} value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} />
            {!hasSecondToolbarMetadata && compareControls}
          </div>
        </div>
        {hasSecondToolbarMetadata && (
          <div className="workspace-toolbar">
            <p className="metadata">
              Ranked against criteria · Version {result.displayed_criteria}
            </p>
            {compareControls}
          </div>
        )}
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
        {!query.isPlaceholderData && result && visibleApplicants.length === 0 && (isNoCvMode || result.rejected_uploads.length === 0) && (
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
              : isNoCvMode ? <p>No applicants are waiting for a CV.</p>
              : mode === 'top' && !querySearch ? <p>No ranked matches yet.</p>
              : <p>No applicants in this view.</p>}
          </div>
        )}
      </div>
      {visibleApplicants.length > 0 && (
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
                    <th role="columnheader" scope="col" className="criteria-column">Criteria met</th>
                    <th role="columnheader" scope="col" className="gaps-column">Required gaps</th>
                    <th role="columnheader" scope="col" className="review-column">Review status</th>
                  </>
                )}
                <th role="columnheader" scope="col" className="actions-column"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {visibleApplicants.map((applicant, rowIndex) => {
                const chosen = selected.some(({ application_id }) => application_id === applicant.application_id);
                const base = `/vacancies/${vacancyId}/applications/${applicant.application_id}`;
                const profileHref = `/candidates/${applicant.candidate_id}?vacancy_id=${vacancyId}&application=${applicant.application_id}${shortlist ? '&from=shortlist' : ''}`;
                const menuOpen = openMenuId === applicant.application_id;
                const matchData = !shortlist ? matchQueries[rowIndex]?.data : undefined;
                const scorableCriteria = matchData?.criteria.filter(
                  (criterion) => criterion.priority !== 'optional' || criterion.maximum_points > 0,
                ) ?? [];
                const totalCriteria = scorableCriteria.length;
                const metCriteria = scorableCriteria.filter(({ state }) => state === 'supported').length;
                const needsCvUpload = !shortlist && !closed && (applicant.state === 'no_cv' || applicant.state === 'needs_file');
                const uncompareable = applicant.state === 'no_cv' || applicant.state === 'needs_file' || applicant.state === 'extraction_failed';

                return (
                  <tr role="row" key={applicant.application_id}>
                    <td role="cell" className="applicant-select">
                      <label className="row-check">
                        <input
                          type="checkbox"
                          aria-label={`Compare ${applicant.name}`}
                          title={uncompareable ? 'Upload a readable CV before comparing' : undefined}
                          checked={chosen}
                          disabled={uncompareable || (!chosen && selected.length >= 3)}
                          onChange={() => setSelected((previous) => chosen ? previous.filter(({ application_id }) => application_id !== applicant.application_id) : [...previous, { application_id: applicant.application_id, name: applicant.name }])}
                        />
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
                          <Link href={profileHref} className="row-action text-link text-left font-semibold break-normal [overflow-wrap:break-word]">
                            {applicant.name}
                          </Link>
                          {applicant.filename && <p className="text-[11px] text-secondary truncate" title={applicant.filename}>{applicant.filename}</p>}
                        </div>
                      </div>
                    </td>
                    <td role="cell" className="applicant-score">
                      <span className="cell-label" aria-hidden="true">Match score</span>
                      {applicant.score !== null ? (
                        <WorkspaceScore score={applicant.score}>
                          <button type="button" className="row-action text-link text-left text-foreground font-semibold tabular-nums"
                            aria-label={`${scoreText(applicant.score)} · Match score for ${applicant.name}`} onClick={() => openMatchReview(applicant.application_id)}>
                            <span aria-hidden="true">{applicant.score}</span>
                            <span className="sr-only">{scoreText(applicant.score)}</span>
                          </button>
                        </WorkspaceScore>
                      ) : <span aria-label="No score">—</span>}
                    </td>
                    {!shortlist && (
                      <td role="cell" className="applicant-criteria tabular-nums">
                        <span className="cell-label" aria-hidden="true">Criteria met</span>
                        {totalCriteria > 0 ? `${metCriteria} / ${totalCriteria}` : <span className="text-secondary">—</span>}
                      </td>
                    )}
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
                        {needsCvUpload ? (
                          <Button
                            variant="ghost"
                            size="sm"
                            type="button"
                            data-application-id={applicant.application_id}
                            aria-label={`${applicant.state === 'no_cv' ? 'Add CV' : 'Replace CV'} for ${applicant.name}`}
                            onClick={() => setCvUploadApplicant(applicant)}
                          >
                            <Upload className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                            {applicant.state === 'no_cv' ? 'Add CV' : 'Replace CV'}
                          </Button>
                        ) : (
                          <Button
                            variant="ghost"
                            size="sm"
                            type="button"
                            data-application-id={applicant.application_id}
                            aria-label={`Review ${applicant.name}`}
                            onClick={() => openMatchReview(applicant.application_id)}
                          >
                            <ArrowRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Review
                          </Button>
                        )}
                        <div className="applicant-menu-anchor" ref={menuOpen ? menuContainerRef : undefined}>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            className="applicant-menu"
                            aria-label="Applicant actions"
                            title="Applicant actions"
                            aria-expanded={menuOpen}
                            onClick={() => setOpenMenuId((current) => current === applicant.application_id ? undefined : applicant.application_id)}
                          >
                            <Ellipsis className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                          </Button>
                          {menuOpen && (
                            <div className="applicant-popover">
                              <Link className="row-action text-link" href={profileHref} onClick={() => setOpenMenuId(undefined)}>
                                Candidate profile
                              </Link>
                              <button
                                type="button"
                                className="row-action text-link text-left"
                                onClick={() => openMatchReview(applicant.application_id)}
                              >
                                Review match
                              </button>
                              <button
                                type="button"
                                className="row-action text-left text-danger underline"
                                onClick={() => {
                                  setOpenMenuId(undefined);
                                  remove.reset();
                                  setRemoving(applicant);
                                }}
                              >
                                Remove from this vacancy
                              </button>
                              {applicant.job_id && (
                                <details className="metadata border-t border-border pt-1">
                                  <summary>Processing details</summary>
                                  <p>Job ID {applicant.job_id}</p>
                                  {applicant.error && <p>{applicant.error}</p>}
                                  {result?.scoring_version && <p>{result.scoring_version}</p>}
                                </details>
                              )}
                              {!closed && (applicant.state === 'needs_file' || applicant.state === 'no_cv' || applicant.state === 'extraction_failed') && (
                                <div className="border-t border-border pt-1">
                                  <FileRecovery
                                    replacement={`${base}/cv`}
                                    retry={applicant.filename ? `${base}/cv/retry` : undefined}
                                    allowReplace={applicant.state !== 'extraction_failed'}
                                    onChanged={() => {
                                      setOpenMenuId(undefined);
                                      invalidate();
                                    }}
                                  />
                                </div>
                              )}
                            </div>
                          )}
                        </div>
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
      {!isNoCvMode && unreadableRejectedUploads.length > 0 && (
        <section className="workspace-section grid gap-2 border-t border-border" aria-label="Rejected uploads">
          <h3>Needs a readable file</h3>
          <ul className="divide-y divide-border">
            {unreadableRejectedUploads.map((file) => (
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
      {!isNoCvMode && demoRejectedUploads.length > 0 && (
        <section className="workspace-section grid gap-2 border-t border-border" aria-label="Rejected demo uploads">
          <h3>Not available in synthetic demo</h3>
          <ul className="divide-y divide-border">
            {demoRejectedUploads.map((file) => (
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
      {result && (mode !== 'top' || Boolean(querySearch)) && (totalMatching > PAGE_SIZE || offset > 0) && (
        <nav className="action-row workspace-section justify-end border-t border-border tabular-nums" aria-label="Applicant pages">
          <Button variant="outline" disabled={offset === 0 || query.isPlaceholderData} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
          <span>{totalMatching ? `${Math.min(offset + 1, totalMatching)}–${Math.min(offset + PAGE_SIZE, totalMatching)} of ${totalMatching}` : '0 applicants'}</span>
          <Button variant="outline" disabled={offset + PAGE_SIZE >= totalMatching || query.isPlaceholderData} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
        </nav>
      )}
      {result && mode === 'top' && !querySearch && totalMatching > PAGE_SIZE && (
        <p className="workspace-section metadata border-t border-border">Showing the top {Math.min(PAGE_SIZE, totalMatching)} of {totalMatching} ranked applicants.</p>
      )}
      {activeMatchId && (
        <MatchDialog
          key={activeMatchId}
          vacancyId={vacancyId}
          vacancyTitle={vacancyTitle}
          applicationId={activeMatchId}
          backLabel={shortlist ? 'Back to shortlist' : 'Back to applicants'}
          onClose={() => {
            const targetId = activeMatchId;
            if (openMatch) {
              setOpenMatch(undefined);
            }
            if (directApplicationId) {
              onCloseDirectApplication?.();
            }
            requestAnimationFrame(() => {
              const rowButton = tableRef.current?.querySelector<HTMLElement>(`[data-application-id="${targetId}"]`);
              (rowButton ?? applicantsHeadingRef?.current)?.focus();
            });
          }}
        />
      )}
      {comparing && <CompareDialog vacancyId={vacancyId} criteriaVersion={result?.displayed_criteria} applicants={selected} onClose={() => setComparing(false)} />}
      {cvUploadApplicant && (
        <ApplicantCvDialog
          vacancyId={vacancyId}
          applicant={cvUploadApplicant}
          onClose={() => setCvUploadApplicant(undefined)}
          onUploaded={invalidate}
        />
      )}
      {removing && (
        <WorkspaceDialog label="Remove from this vacancy" onClose={() => setRemoving(undefined)} dismissible={!remove.isPending} size="max-w-md">
          <WorkspaceDialogHeader title="Remove from this vacancy" disabled={remove.isPending} />
          <div className="grid gap-3 px-[22px] py-5">
            <p className="font-semibold text-foreground [overflow-wrap:anywhere]">
              Remove {removing.name} from this vacancy?
            </p>
            <Dialog.Description className="text-sm text-secondary">
              Their candidate profile, CV and other applications will remain available.
            </Dialog.Description>
            {remove.isError && <p role="alert" className="feedback feedback-error">{remove.error.message}</p>}
          </div>
          <WorkspaceDialogFooter>
            <Dialog.Close render={<Button variant="outline" disabled={remove.isPending} />}>Cancel</Dialog.Close>
            <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate(removing)}>
              {remove.isPending ? 'Removing…' : 'Remove from this vacancy'}
            </Button>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
      )}
    </section>
  );
}
