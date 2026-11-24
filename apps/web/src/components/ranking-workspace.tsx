'use client';

import Link from 'next/link';
import { useDeferredValue, useState } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { MatchDialog, scoreText } from '@/components/match-dialog';
import { Button } from '@/components/ui/button';
import { cvError, cvFileTypes } from '@/components/upload-panel';
import { WorkspaceDialog } from '@/components/workspace-dialog';
import { request } from '@/lib/api';

type RankingPage = components['schemas']['RankingPage'];
type Applicant = components['schemas']['RankedApplicant'];
type MatchDetail = components['schemas']['MatchDetail'];
type Mode = 'top' | 'all' | 'shortlist' | 'needs_file' | 'insufficient';

const PAGE_SIZE = 20;
const statusLabels: Record<Applicant['state'], string> = {
  ranked: 'Ranked',
  insufficient: 'Insufficient CV evidence',
  processing: 'Processing CV',
  needs_file: 'Needs a readable file',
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

export function RankingProgress({ ranking }: { ranking: RankingPage }) {
  const { counts } = ranking;
  return (
    <div className="grid gap-2 text-sm text-[#4c6256]">
      <p role="status" className="flex flex-wrap gap-x-4 gap-y-1" aria-label="CV processing counts">
        <span><strong>{counts.ranked}</strong> ranked</span>
        <span><strong>{counts.processing}</strong> processing</span>
        <span><strong>{counts.needs_file}</strong> need a readable file</span>
        {counts.insufficient > 0 && <span><strong>{counts.insufficient}</strong> with insufficient evidence</span>}
        {counts.awaiting_criteria > 0 && <span><strong>{counts.awaiting_criteria}</strong> awaiting criteria</span>}
        {counts.no_cv > 0 && <span><strong>{counts.no_cv}</strong> without a CV</span>}
      </p>
      {ranking.in_progress && <p><strong>Ranking in progress.</strong> Positions can change as work finishes.</p>}
      {ranking.displayed_criteria !== null && (
        <p>
          Showing results for criteria version {ranking.displayed_criteria}.
          {ranking.displayed_criteria !== ranking.active_criteria && ` Version ${ranking.active_criteria} is active and its results will appear together when ready.`}
        </p>
      )}
    </div>
  );
}

function FileRecovery({ replacement, retry, onChanged }: {
  replacement: string;
  retry?: string;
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
      <details>
        <summary className="cursor-pointer text-sm font-medium text-[#245346]">Replace CV</summary>
        <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(event) => { event.preventDefault(); mutation.mutate('replace'); }}>
          <input aria-label="Replacement CV" type="file" accept={cvFileTypes} className="min-w-0 max-w-full text-sm" onChange={(event) => setFile(event.target.files?.[0])} />
          <Button type="submit" disabled={!file || mutation.isPending}>Upload replacement</Button>
        </form>
      </details>
      {mutation.isError && <p role="alert" className="text-sm text-[#9e4b3e]">{mutation.error.message}</p>}
    </div>
  );
}

function CompareDialog({ vacancyId, applicants, onClose }: { vacancyId: string; applicants: string[]; onClose: () => void }) {
  const matches = useQueries({ queries: applicants.map((id) => ({
    queryKey: ['match', vacancyId, id],
    queryFn: () => request<MatchDetail>(`/vacancies/${vacancyId}/applications/${id}/match`),
  })) });
  const items = matches.flatMap((item) => item.data ? [item.data] : []);
  return (
    <WorkspaceDialog label="Compare applicants" onClose={onClose} size="max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e5ebe2] p-4">
        <Dialog.Title className="text-lg font-semibold">Compare applicants</Dialog.Title>
        <Dialog.Close render={<Button variant="outline" />}>Close</Dialog.Close>
      </div>
      <div className="overflow-y-auto p-4">
        {matches.some((match) => match.isPending) && <p role="status">Loading matches…</p>}
        {matches.some((match) => match.isError) && <p role="alert">One or more matches could not be loaded.</p>}
        {new Set(items.map((item) => `${item.criteria_version}:${item.scoring_version}`)).size > 1 ? (
          <p>Ranking results changed while loading this comparison. Close and reopen to compare the current results.</p>
        ) : (
          <ul className="grid gap-4 md:grid-cols-[repeat(auto-fit,minmax(0,1fr))]">
            {items.map((match) => (
              <li key={match.application_id} className="min-w-0 rounded-lg border border-[#dce3d9] p-4 [overflow-wrap:anywhere]">
                <h3 className="text-base font-semibold">{match.name}</h3>
                <p className="mt-1 text-sm">{match.score !== null ? scoreText(match.score) : match.criteria.length ? 'Insufficient CV evidence' : 'No match result yet'}</p>
                <ul className="mt-3 space-y-3 text-sm">
                  {match.criteria.map((criterion) => (
                    <li key={criterion.criterion_id} className="border-t border-[#e5ebe2] pt-2">
                      <p><strong>{criterion.name}</strong> · {criterion.earned_points} of {criterion.maximum_points} points</p>
                      <p className="text-[#4c6256]">{criterion.reason}</p>
                      {criterion.citations[0] && <blockquote className="mt-1 border-l-2 border-[#c4d4c8] pl-2">{criterion.citations[0].excerpt}</blockquote>}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        )}
      </div>
    </WorkspaceDialog>
  );
}

export function RankingWorkspace({ vacancyId, closed, enabled = true, shortlist = false, onSetCriteria }: {
  vacancyId: string;
  closed: boolean;
  enabled?: boolean;
  shortlist?: boolean;
  onSetCriteria?: () => void;
}) {
  const [mode, setMode] = useState<Mode>(shortlist ? 'shortlist' : 'top');
  const [search, setSearch] = useState('');
  const querySearch = useDeferredValue(search.trim());
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const [openMatch, setOpenMatch] = useState<string>();
  const [removing, setRemoving] = useState<Applicant>();
  const [removed, setRemoved] = useState<Applicant>();
  const queryClient = useQueryClient();
  const effectiveMode = mode === 'top' && querySearch ? 'all' : mode;
  const query = useRanking(vacancyId, effectiveMode, querySearch, offset, enabled);
  const result = query.data;
  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['match', vacancyId] });
    void queryClient.invalidateQueries({ queryKey: ['upload-history', vacancyId] });
  };
  const remove = useMutation({
    mutationFn: (applicant: Applicant) => request(`/vacancies/${vacancyId}/applications/${applicant.application_id}`, { method: 'DELETE' }),
    onSuccess: (_, applicant) => {
      setSelected((previous) => previous.filter((id) => id !== applicant.application_id));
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
  }

  return (
    <section className="workspace-card grid gap-4 p-6" aria-label={shortlist ? 'Shortlist' : 'Applicant ranking'}>
      <h2>{shortlist ? 'Shortlist' : 'Applicants'}</h2>
      {removed && <p role="status" className="text-sm text-[#245346]">
        Removed {removed.name} from this vacancy.{' '}
        <Link className="underline" href={`/candidates/${removed.candidate_id}`}>Open candidate profile</Link>
      </p>}
      {!shortlist && result && <RankingProgress ranking={result} />}
      {!shortlist && result?.active_criteria === null && !closed && (
        <Button type="button" className="justify-self-start" onClick={onSetCriteria}>Set criteria to start ranking</Button>
      )}
      {!shortlist && (
        <div className="flex flex-wrap gap-2" aria-label="Applicant filters">
          <Button variant={mode === 'top' ? 'secondary' : 'outline'} aria-pressed={mode === 'top'} onClick={() => changeMode('top')}>Top matches</Button>
          <Button variant={mode === 'all' ? 'secondary' : 'outline'} aria-pressed={mode === 'all'} onClick={() => changeMode('all')}>View all applicants</Button>
          {result && (result.counts.insufficient > 0 || mode === 'insufficient') && (
            <Button variant={mode === 'insufficient' ? 'secondary' : 'outline'} aria-pressed={mode === 'insufficient'} onClick={() => changeMode('insufficient')}>Insufficient evidence</Button>
          )}
          {result && (result.counts.needs_file > 0 || mode === 'needs_file') && (
            <Button variant={mode === 'needs_file' ? 'secondary' : 'outline'} aria-pressed={mode === 'needs_file'} onClick={() => changeMode('needs_file')}>Needs a readable file</Button>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <label className="grid min-w-0 max-w-sm grow gap-1 text-sm font-medium">
          <span>{shortlist ? 'Search shortlist' : 'Search applicants'}</span>
          <input type="search" maxLength={200} value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }}
            className="w-full rounded-lg border border-[#c5d2c8] px-3 py-2 text-sm" />
        </label>
        <Button variant="outline" disabled={selected.length < 2} onClick={() => setComparing(true)}>Compare{selected.length ? ` (${selected.length})` : ''}</Button>
      </div>
      {query.isPending && <p role="status">Loading applicants…</p>}
      {query.isError && <p role="alert">Applicants could not be loaded. <button className="underline" type="button" onClick={() => void query.refetch()}>Try again</button></p>}
      {result && result.applicants.length === 0 && result.rejected_uploads.length === 0 && (
        <p className="text-sm text-[#4c6256]">
          {querySearch ? 'No applicants match this search.' : shortlist ? 'No shortlisted candidates yet.' : effectiveMode === 'top' ? 'No ranked matches yet.' : 'No applicants in this view.'}
        </p>
      )}
      {result && result.applicants.length > 0 && (
        <>
          <div aria-hidden="true" className="hidden gap-4 border-b border-[#dce3d9] pb-2 text-sm font-semibold md:grid md:grid-cols-[3rem_minmax(0,1fr)_minmax(0,1.3fr)_8rem]">
            <span>Rank</span><span>Candidate</span><span>Match</span><span>Review</span>
          </div>
          <ul aria-label={shortlist ? 'Shortlisted applicants' : 'Applicant matches'} className="grid gap-3 md:gap-0">
            {result.applicants.map((applicant) => {
              const chosen = selected.includes(applicant.application_id);
              const base = `/vacancies/${vacancyId}/applications/${applicant.application_id}`;
              return (
                <li key={applicant.application_id} className="grid min-w-0 gap-2 rounded-lg border border-[#e5ebe2] bg-white p-3 md:grid-cols-[3rem_minmax(0,1fr)_minmax(0,1.3fr)_8rem] md:gap-x-4 md:rounded-none md:border-x-0 md:border-t-0 md:bg-transparent md:px-0">
                  <div className="text-sm font-semibold text-[#4c6256]">{applicant.rank !== null && <span aria-label={`Rank ${applicant.rank}`}>#{applicant.rank}</span>}</div>
                  <div className="min-w-0">
                    <p className="text-base font-semibold">{applicant.name}</p>
                    {applicant.shortlisted && <p className="text-sm text-[#245346]">Shortlisted</p>}
                    <label className="mt-2 inline-flex items-center gap-2 text-sm">
                      <input type="checkbox" aria-label={`Compare ${applicant.name}`} checked={chosen} disabled={!chosen && selected.length >= 3} onChange={() => setSelected((previous) => chosen ? previous.filter((id) => id !== applicant.application_id) : [...previous, applicant.application_id])} />
                      <span>Compare</span>
                    </label>
                  </div>
                  <div className="grid min-w-0 content-start gap-1 text-sm">
                    {applicant.score !== null && (
                      <button type="button" aria-label={`${scoreText(applicant.score)} · How this score was calculated for ${applicant.name}`} className="justify-self-start font-semibold text-[#245346] underline underline-offset-2" onClick={() => setOpenMatch(applicant.application_id)}>
                        {scoreText(applicant.score)}
                      </button>
                    )}
                    {(applicant.score === null || applicant.state !== 'ranked') && <p>{statusLabels[applicant.state]}</p>}
                    {applicant.required_gaps.length > 0 && (
                      <p className="text-[#785500]">Required gaps · {applicant.required_gaps.join(', ')}</p>
                    )}
                    {shortlist && applicant.latest_note && <p className="text-[#4c6256]">{applicant.latest_note}</p>}
                    {applicant.state === 'needs_file' && <p>{cvError(applicant.error)}</p>}
                    {!closed && (applicant.state === 'needs_file' || applicant.state === 'no_cv') && (
                      <FileRecovery replacement={`${base}/cv`} retry={applicant.filename ? `${base}/cv/retry` : undefined} onChanged={invalidate} />
                    )}
                  </div>
                  <div className="flex min-w-0 flex-wrap items-start gap-2 md:flex-col">
                    <Button aria-label={`View match for ${applicant.name}`} onClick={() => setOpenMatch(applicant.application_id)}>View match</Button>
                    <details className="text-sm text-[#4c6256]">
                      <summary className="cursor-pointer">Applicant actions</summary>
                      <div className="grid gap-2 pt-2">
                        <Link className="text-[#245346] underline" href={`/candidates/${applicant.candidate_id}?vacancy_id=${vacancyId}`}>Candidate profile</Link>
                        <button type="button" className="text-left text-[#9e4b3e] underline" onClick={() => { remove.reset(); setRemoving(applicant); }}>Remove from this vacancy</button>
                        {applicant.job_id && <details className="text-xs">
                          <summary className="cursor-pointer">Processing details</summary>
                          <p>Job ID {applicant.job_id}</p>
                          {applicant.error && <p>{applicant.error}</p>}
                          {result.scoring_version && <p>{result.scoring_version}</p>}
                        </details>}
                      </div>
                    </details>
                  </div>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {result?.rejected_uploads.map((file) => (
        <article key={`${file.batch_id}:${file.ordinal}`} className="grid gap-2 rounded-lg border border-[#e5ebe2] p-3 text-sm">
          <p className="font-semibold">{file.filename}</p>
          <p>{cvError(file.error)}</p>
          {!closed && <FileRecovery replacement={`/vacancies/${vacancyId}/uploads/${file.batch_id}/${file.ordinal}/replacement`} onChanged={invalidate} />}
        </article>
      ))}
      {result && effectiveMode !== 'top' && (result.total_matching > PAGE_SIZE || offset > 0) && (
        <nav className="flex flex-wrap items-center gap-3 text-sm" aria-label="Applicant pages">
          <Button variant="outline" disabled={offset === 0 || query.isPlaceholderData} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</Button>
          <span>{result.total_matching ? `${Math.min(offset + 1, result.total_matching)}–${Math.min(offset + PAGE_SIZE, result.total_matching)} of ${result.total_matching}` : '0 applicants'}</span>
          <Button variant="outline" disabled={offset + PAGE_SIZE >= result.total_matching || query.isPlaceholderData} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
        </nav>
      )}
      {result && effectiveMode === 'top' && result.total_matching > 0 && (
        <p className="text-sm text-[#4c6256]">Showing the top {Math.min(PAGE_SIZE, result.total_matching)} of {result.total_matching} ranked applicants.</p>
      )}
      {openMatch && <MatchDialog key={openMatch} vacancyId={vacancyId} applicationId={openMatch} onClose={() => setOpenMatch(undefined)} />}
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
