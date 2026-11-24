'use client';

import { useId, useRef, useState } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { CVCorrection } from '@/components/cv-correction';
import { citationPage, OriginalCV, type Citation } from '@/components/original-cv';
import { Button } from '@/components/ui/button';
import { WorkspaceDialog } from '@/components/workspace-dialog';
import { request } from '@/lib/api';

type MatchDetail = components['schemas']['MatchDetail'];
type ReviewRead = components['schemas']['ReviewRead'];

export function scoreText(score: number) {
  return `${score} out of 100`;
}

const states: Record<components['schemas']['RankedCriterion']['state'], string> = {
  supported: 'Supported',
  partially_supported: 'Partly supported',
  contradicted: 'Requirement unmet',
  not_demonstrated: 'Evidence missing',
  needs_review: 'Evidence unclear',
  conflicting_evidence: 'Conflicting evidence',
};
const inputClass = 'w-full rounded-lg border border-[#c5d2c8] px-3 py-2 text-sm';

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
    <form className="grid gap-2 border-b border-[#e5ebe2] bg-[#f6f7f2] px-4 py-3" onSubmit={(event) => { event.preventDefault(); review.mutate(); }}>
      <label className="grid gap-1 text-sm">
        {action === 'note' ? 'Note' : 'Reason for changing the shortlist'}
        <textarea autoFocus className={inputClass} rows={2} required value={text} maxLength={action === 'note' ? 10000 : 2000} onChange={(event) => setText(event.target.value)} />
      </label>
      {review.isError && <p role="alert" className="text-sm text-[#9e4b3e]">{review.error.message}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={!text.trim() || review.isPending}>{action === 'note' ? 'Save note' : shortlisted ? 'Remove from shortlist' : 'Confirm shortlist'}</Button>
        <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

export function MatchDialog({ vacancyId, applicationId, onClose }: { vacancyId: string; applicationId: string; onClose: () => void }) {
  const client = useQueryClient();
  const id = useId();
  const tabs = useRef<HTMLDivElement>(null);
  const cvPanel = useRef<HTMLElement>(null);
  const [view, setView] = useState<'match' | 'cv'>('match');
  const [location, setLocation] = useState<{ documentId?: string; page: number; selected?: { criterion: string; citation: Citation } }>();
  const [action, setAction] = useState<'shortlist' | 'note'>();
  const [correcting, setCorrecting] = useState(false);
  const [correctionId, setCorrectionId] = useState<string>();
  const [announcement, setAnnouncement] = useState('');
  const matchKey = ['match', vacancyId, applicationId];
  const query = useQuery({
    queryKey: matchKey,
    queryFn: ({ signal }) => request<MatchDetail>(`/vacancies/${vacancyId}/applications/${applicationId}/match`, { signal }),
    refetchInterval: 2000,
  });
  const reviews = useQuery({
    queryKey: ['reviews', applicationId],
    queryFn: () => request<ReviewRead[]>(`/applications/${applicationId}/reviews`),
  });
  const match = query.data;
  const breakdownId = `${id}-breakdown`;
  const cvId = `${id}-cv`;
  const cvTab = `${id}-cv-tab`;
  const matchTab = `${id}-match-tab`;
  const currentLocation = location?.documentId === match?.document?.id ? location : undefined;
  const selected = currentLocation?.selected;
  const status = correctionId
    ? match?.profile_id === correctionId ? 'Match updated.' : 'Correction saved. Updating the match…'
    : announcement;

  function chooseCitation(criterion: string, citation: Citation) {
    setLocation({ documentId: match?.document?.id, page: citationPage(citation) ?? 1, selected: { criterion, citation } });
    setView('cv');
    if (tabs.current?.offsetParent) requestAnimationFrame(() => cvPanel.current?.focus());
  }

  function refresh() {
    void client.invalidateQueries({ queryKey: matchKey });
    void client.invalidateQueries({ queryKey: ['ranking', vacancyId] });
    void client.invalidateQueries({ queryKey: ['reviews', applicationId] });
  }

  return (
    <WorkspaceDialog label={match ? `Match for ${match.name}` : 'Applicant match'} size="max-w-6xl" onClose={onClose}>
      <header className="grid gap-3 border-b border-[#e5ebe2] px-4 py-3 md:px-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 [overflow-wrap:anywhere]">
            <Dialog.Title className="text-xl font-semibold">{match?.name ?? 'Applicant match'}</Dialog.Title>
            {match?.criteria_version !== null && match?.criteria_version !== undefined && (
              <p className="text-sm text-[#4c6256]">Criteria version {match.criteria_version}</p>
            )}
          </div>
          <Dialog.Close render={<Button variant="outline" />}>Close</Dialog.Close>
        </div>
        {match && <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant={match.shortlisted ? 'outline' : 'default'} aria-expanded={action === 'shortlist'} onClick={() => setAction(action === 'shortlist' ? undefined : 'shortlist')}>
            {match.shortlisted ? 'Shortlisted' : 'Shortlist'}
          </Button>
          <Button type="button" variant="outline" aria-expanded={action === 'note'} onClick={() => setAction(action === 'note' ? undefined : 'note')}>Add note</Button>
        </div>}
        {status && <p role="status" className="text-sm text-[#245346]">{status}</p>}
      </header>
      {action && match && <ReviewEditor key={action} applicationId={applicationId} shortlisted={match.shortlisted} action={action}
        onSaved={() => {
          refresh();
          setCorrectionId(undefined);
          setAnnouncement(action === 'note' ? 'Note saved.' : 'Shortlist updated.');
          setAction(undefined);
        }}
        onCancel={() => setAction(undefined)}
      />}
      {query.isPending && <p className="p-4" role="status">Loading match…</p>}
      {query.isError && <p className="p-4" role="alert">This applicant match is unavailable.</p>}
      {match && (
        <>
          <div ref={tabs} role="tablist" aria-label="Match views" className="flex flex-wrap gap-1 border-b border-[#e5ebe2] px-4 md:hidden"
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
          <div className="grid min-h-0 flex-1 overflow-y-auto md:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] md:overflow-hidden">
            <section id={breakdownId} role="tabpanel" aria-labelledby={matchTab} className={`min-w-0 space-y-4 p-4 md:block md:overflow-y-auto md:p-5 [overflow-wrap:anywhere] ${view === 'match' ? 'block' : 'hidden'}`}>
              <div className="space-y-1">
                <h2 className="mb-0 text-xl">{match.score !== null ? 'How this score was calculated' : match.criteria.length ? 'Insufficient CV evidence' : 'Match breakdown'}</h2>
                {match.score !== null ? <p className="text-lg font-semibold">{scoreText(match.score)}</p> :
                  <p className="text-sm text-[#4c6256]">{match.criteria.length ? 'The CV did not provide enough evidence to assess any weighted criterion.' : 'No match result is available yet.'}</p>}
              </div>
              {match.criteria.length > 0 && <ul className="grid gap-3">
                {match.criteria.map((criterion) => (
                  <li key={criterion.criterion_id} className={`grid gap-2 rounded-lg border p-3 text-sm ${selected?.criterion === criterion.criterion_id ? 'border-[#53816e] bg-[#f4f8f4]' : 'border-[#dce3d9]'}`}>
                    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                      <h3 className="min-w-0 font-semibold">{criterion.name}</h3>
                      <strong>{criterion.earned_points} of {criterion.maximum_points} points</strong>
                    </div>
                    <p className="text-[#4c6256]">{criterion.priority === 'mandatory' ? 'Required' : 'Preferred'} · {states[criterion.state]}</p>
                    <p>{criterion.reason}</p>
                    {criterion.citations.length ? (
                      <ul className="grid gap-2">
                        {criterion.citations.map((citation) => {
                          const page = citationPage(citation);
                          return <li key={`${citation.block_id}:${citation.start}:${citation.end}`}>
                            <button type="button" className="text-left text-[#245346] underline underline-offset-2"
                              onClick={() => chooseCitation(criterion.criterion_id, citation)}>
                              {page ? `Page ${page}` : 'Open CV passage'} · “{citation.excerpt}”
                            </button>
                          </li>;
                        })}
                      </ul>
                    ) : <p className="text-[#4c6256]">No supporting passage found</p>}
                    <details className="text-xs text-[#4c6256]">
                      <summary className="cursor-pointer">Evaluation details</summary>
                      <p>{criterion.reason_code}</p>
                      <p>{match.scoring_version} · {match.as_of_date}</p>
                    </details>
                  </li>
                ))}
              </ul>}
              {match.document && match.correction_profile_id && (
                correcting ? <CVCorrection key={match.correction_profile_id} profileId={match.correction_profile_id} document={match.document}
                  onSaved={(profile) => { setCorrecting(false); setCorrectionId(profile.id); refresh(); }} onCancel={() => setCorrecting(false)} />
                  : <Button type="button" variant="outline" onClick={() => setCorrecting(true)}>Correct extracted detail</Button>
              )}
              <section aria-labelledby={`${id}-notes`} className="grid gap-2 border-t border-[#e5ebe2] pt-3 text-sm">
                <h3 id={`${id}-notes`} className="font-semibold">Notes and shortlist history</h3>
                {reviews.isError && <p role="alert">Review history could not be loaded.</p>}
                {reviews.data?.length === 0 && <p className="text-[#4c6256]">No review actions yet.</p>}
                <ul className="grid gap-2">
                  {reviews.data?.map((review) => (
                    <li key={review.id} className="whitespace-pre-wrap">
                      {review.shortlisted !== null && <p className="font-medium">{review.shortlisted ? 'Shortlisted' : 'Removed from shortlist'}</p>}
                      {review.reason && <p>{review.reason}</p>}
                      {review.note && <p>{review.note}</p>}
                      <time className="text-xs text-[#4c6256]" dateTime={review.created_at}>{new Date(review.created_at).toLocaleString()}</time>
                    </li>
                  ))}
                </ul>
              </section>
            </section>
            <section ref={cvPanel} id={cvId} role="tabpanel" aria-labelledby={cvTab} tabIndex={-1}
              className={`min-w-0 space-y-3 bg-[#f6f7f2] p-4 md:block md:overflow-y-auto md:border-l md:border-[#e5ebe2] md:p-5 ${view === 'cv' ? 'block' : 'hidden'}`}>
              <h2 className="mb-0 text-xl">Original CV</h2>
              {match.document ? <OriginalCV key={match.document.id} document={match.document} page={currentLocation?.page ?? 1}
                citation={selected?.citation} onPage={(page) => setLocation({ documentId: match.document?.id, page, selected })} />
                : <p className="text-sm text-[#4c6256]">No CV uploaded.</p>}
            </section>
          </div>
        </>
      )}
    </WorkspaceDialog>
  );
}
