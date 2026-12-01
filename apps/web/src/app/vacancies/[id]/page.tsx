'use client';
import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useRef, useState } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { Tabs } from '@base-ui/react/tabs';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { ArrowRight, Pencil, Plus, Trash2, Upload, Users } from 'lucide-react';
import { Button, buttonVariants } from '@/components/ui/button';
import { WorkspacePage } from '@/components/workspace-page';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';
import { WorkspaceStatus } from '@/components/workspace-ui';
import { CriteriaEditor, WORK_TYPES } from '@/components/criteria-editor';
import { CriteriaSuggestions } from '@/components/criteria-suggestions';
import { DeleteVacancyDialog } from '@/components/delete-vacancy-dialog';
import { UploadPanel } from '@/components/upload-panel';
import { RankingWorkspace, RankingProgress, useRanking } from '@/components/ranking-workspace';
import { ApiError, request, requestAll } from '@/lib/api';
import { requestAllRanking } from '@/lib/dashboard';
import { formatDisplayDate, formatShortDisplayDate } from '@/lib/format';
import { notifyWorkspaceSync } from '@/lib/polling';
import { readVacancyLocation, vacancyHref, type VacancyTab } from '@/lib/vacancy-location';

type VacancyRead = components['schemas']['VacancyRead'];
type CriteriaRead = components['schemas']['CriteriaRead'];
type ProposedCriterion = components['schemas']['ProposedCriterion'];
type CandidateRead = components['schemas']['CandidateRead'];
type ApplicationRead = components['schemas']['ApplicationRead'];
type RankingPage = components['schemas']['RankingPage'];
type SettingsRead = components['schemas']['SettingsRead'];
type DemoRead = components['schemas']['DemoRead'];
type Criterion = CriteriaRead['criteria'][number];

const inputClass = 'field';

function isConflict(failure: unknown): boolean {
  return failure instanceof ApiError && failure.code === 'stale_revision';
}

function VacancyDescriptionForm({
  vacancy,
  open,
  onClose,
  onConflict,
  onSaved,
  savedMessage,
}: {
  vacancy: VacancyRead;
  open: boolean;
  onClose: () => void;
  onConflict: () => void;
  onSaved: (msg: string | null) => void;
  savedMessage: string | null;
}) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(vacancy.title);
  const [description, setDescription] = useState(vacancy.description);
  const [confirmingClose, setConfirmingClose] = useState(false);

  const save = useMutation({
    mutationFn: () =>
      request<VacancyRead>(`/vacancies/${vacancy.id}`, {
        method: 'PATCH',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ title, description, expected_revision: vacancy.revision }),
      }),
    onMutate: () => onSaved(null),
    onSuccess: (updated) => {
      queryClient.setQueryData(['vacancy', vacancy.id], updated);
      onSaved('Vacancy saved.');
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      void queryClient.invalidateQueries({ queryKey: ['vacancy-suggestions', vacancy.id] });
    },
    onError: (failure) => {
      if (isConflict(failure)) onConflict();
    },
  });

  const changeStatus = useMutation({
    mutationFn: () =>
      request<VacancyRead>(`/vacancies/${vacancy.id}`, {
        method: 'PATCH',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          status: vacancy.status === 'open' ? 'closed' : 'open',
          expected_revision: vacancy.revision,
        }),
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(['vacancy', vacancy.id], updated);
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      setConfirmingClose(false);
      if (updated.status === 'closed') {
        onSaved('Vacancy closed.');
        onClose();
      } else {
        onSaved('Vacancy reopened.');
      }
    },
    onError: (failure) => {
      setConfirmingClose(false);
      if (isConflict(failure)) onConflict();
    },
  });

  const busy = save.isPending || changeStatus.isPending;
  const titleInput = useRef<HTMLInputElement>(null);
  if (!open) return null;

  return (
    <>
      <WorkspaceDialog label="Edit vacancy" initialFocus={titleInput} dismissible={!busy && !confirmingClose} onClose={onClose}>
        <WorkspaceDialogHeader title="Edit vacancy" disabled={busy} />
        <form
          className="flex min-h-0 flex-1 flex-col"
          aria-label="Vacancy description"
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy) save.mutate();
          }}
        >
          <div className="flex-1 space-y-4 overflow-y-auto px-[22px] py-5">
            <div className="grid gap-1">
              <label className="field-label" htmlFor="detail-title">Vacancy title</label>
              <input ref={titleInput} id="detail-title" className={inputClass} value={title} maxLength={200} disabled={busy} onChange={(event) => setTitle(event.target.value)} required />
            </div>
            <div className="grid gap-1">
              <label className="field-label" htmlFor="detail-description">Description</label>
              <textarea id="detail-description" className={inputClass} rows={5} value={description} maxLength={20000} disabled={busy} onChange={(event) => setDescription(event.target.value)} />
              <p className="text-xs text-secondary">Apply any changes to ranking requirements on the Criteria tab.</p>
            </div>
            {savedMessage && <p role="status" className="feedback feedback-success">{savedMessage}</p>}
            {save.isError && <p role="alert" className="feedback feedback-error">{save.error.message}</p>}
            {changeStatus.isError && <p role="alert" className="feedback feedback-error">{changeStatus.error.message}</p>}
          </div>
          <WorkspaceDialogFooter className="justify-between">
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() => {
                if (vacancy.status === 'closed') {
                  changeStatus.mutate();
                } else {
                  setConfirmingClose(true);
                }
              }}
            >
              {changeStatus.isPending ? 'Updating status…' : vacancy.status === 'open' ? 'Close vacancy' : 'Reopen vacancy'}
            </Button>
            <div className="action-row">
              <Dialog.Close render={<Button type="button" variant="outline" disabled={busy} />}>
                Cancel
              </Dialog.Close>
              <Button
                type="submit"
                aria-label="Save description"
                disabled={busy || title.trim() === ''}
              >
                {save.isPending ? 'Saving…' : 'Save description'}
              </Button>
            </div>
          </WorkspaceDialogFooter>
        </form>
      </WorkspaceDialog>

      {confirmingClose && (
        <WorkspaceDialog
          label="Close vacancy?"
          size="max-w-md"
          dismissible={!changeStatus.isPending}
          onClose={() => setConfirmingClose(false)}
        >
          <WorkspaceDialogHeader title="Close vacancy?" disabled={changeStatus.isPending} />
          <div className="px-[22px] py-5">
            <Dialog.Description className="text-sm text-secondary">
              Close <strong className="text-foreground">{vacancy.title}</strong>? New uploads and criteria changes are paused while closed, and you can reopen it at any time.
            </Dialog.Description>
          </div>
          <WorkspaceDialogFooter>
            <Dialog.Close render={<Button type="button" variant="outline" disabled={changeStatus.isPending} />}>
              Cancel
            </Dialog.Close>
            <Button
              type="button"
              variant="destructive"
              disabled={changeStatus.isPending}
              onClick={() => changeStatus.mutate()}
            >
              {changeStatus.isPending ? 'Closing…' : 'Confirm close vacancy'}
            </Button>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
      )}
    </>
  );
}

function criterionSummary(criterion: Criterion): string {
  switch (criterion.evaluation_strategy) {
    case 'skill_presence':
      return skillSummary(criterion.evaluation_config);
    case 'requirement_evidence':
      return criterion.evaluation_config.requirement;
    case 'experience_duration': {
      const parts = [`${criterion.evaluation_config.minimum_months} months`];
      if (criterion.evaluation_config.scope_description) {
        parts.push(criterion.evaluation_config.scope_description);
      }
      if (criterion.evaluation_config.accepted_work_types?.length) {
        const labels = criterion.evaluation_config.accepted_work_types.map(
          (wt) => WORK_TYPES.find((item) => item.value === wt)?.label ?? wt.replaceAll('_', ' '),
        );
        parts.push(labels.join(', '));
      }
      return parts.join(' · ');
    }
  }
}

function renderInlineBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) =>
    part.startsWith('**') && part.endsWith('**') && part.length > 4 ? (
      <strong key={idx} className="font-semibold text-foreground">{part.slice(2, -2)}</strong>
    ) : (
      part
    ),
  );
}

function FormattedJobDescription({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  let bullets: string[] = [];

  const flushBullets = (keyPrefix: number) => {
    if (bullets.length === 0) return;
    blocks.push(
      <ul key={`list-${keyPrefix}`} className="list-disc space-y-1 pl-5 text-secondary">
        {bullets.map((item, idx) => (
          <li key={idx}>{renderInlineBold(item)}</li>
        ))}
      </ul>,
    );
    bullets = [];
  };

  lines.forEach((rawLine, index) => {
    const trimmed = rawLine.trim();
    const bulletMatch = /^(?:[-*•])\s+(.+)$/.exec(trimmed);
    if (bulletMatch) {
      bullets.push(bulletMatch[1]);
      return;
    }
    flushBullets(index);
    if (!trimmed) return;
    const headingMatch = /^#{1,4}\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const headingText = headingMatch[1].replace(/^\*\*(.+)\*\*$/, '$1');
      blocks.push(
        <h4 key={`h-${index}`} className="font-semibold text-foreground">
          {headingText}
        </h4>,
      );
      return;
    }
    blocks.push(
      <p key={`p-${index}`} className="text-secondary">
        {renderInlineBold(trimmed)}
      </p>,
    );
  });
  flushBullets(lines.length);

  return <div className="grid gap-2.5">{blocks}</div>;
}

function skillSummary(config: { skill: string; alternative_skills?: string[] }): string {
  return [config.skill, ...(config.alternative_skills ?? [])].join(' or ');
}

function VacancyWorkspaceContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const vacancyId = params.id;
  const queryClient = useQueryClient();

  const vacancyLocation = readVacancyLocation(searchParams);
  const tab = vacancyLocation.tab;

  const tabList = useRef<HTMLDivElement>(null);
  const applicantsHeadingRef = useRef<HTMLHeadingElement>(null);
  const uploadButtonRef = useRef<HTMLButtonElement>(null);

  function setTab(next: VacancyTab) {
    router.replace(vacancyHref(vacancyId, { tab: next }), { scroll: false });
  }

  function openTab(next: VacancyTab) {
    router.replace(vacancyHref(vacancyId, { tab: next }), { scroll: false });
    requestAnimationFrame(() => {
      tabList.current?.querySelector<HTMLButtonElement>(`[data-tab="${next}"]`)?.focus();
    });
  }
  const [manual, setManual] = useState(false);
  const [editDescription, setEditDescription] = useState(false);
  const [criteriaActions, setCriteriaActions] = useState<HTMLDivElement | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [descriptionMessage, setDescriptionMessage] = useState<string | null>(null);
  const [criteriaMessage, setCriteriaMessage] = useState<string | null>(null);
  const [manualMessage, setManualMessage] = useState<string | null>(null);
  const [selectedCandidate, setSelectedCandidate] = useState('');
  const [newCandidate, setNewCandidate] = useState('');
  const [populatedProposals, setPopulatedProposals] = useState<ProposedCriterion[] | null>(null);

  const vacancy = useQuery({
    queryKey: ['vacancy', vacancyId],
    queryFn: () => request<VacancyRead>(`/vacancies/${vacancyId}`),
  });
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => request<SettingsRead>('/settings'),
    refetchOnWindowFocus: true,
  });
  const demo = useQuery({
    queryKey: ['software-engineer-demo'],
    queryFn: () => request<DemoRead>('/demo/software-engineer'),
    enabled: settings.data?.llm.supported_providers.includes('mock') === true,
  });
  const candidates = useQuery({
    queryKey: ['candidates'],
    queryFn: ({ signal }) => requestAll<CandidateRead>('/candidates', signal),
    enabled: manual,
  });
  const attachedRanking = useQuery({
    queryKey: ['ranking', vacancyId, 'attached-candidates'],
    queryFn: ({ signal }) => requestAllRanking(vacancyId, '', signal),
    enabled: manual && vacancy.isSuccess,
  });
  const overview = useRanking(vacancyId, 'top', '', 0, tab === 'overview' && vacancy.isSuccess);
  const shortlistSummary = useRanking(vacancyId, 'shortlist', '', 0, vacancy.isSuccess);
  const applicantSummary = useQuery({
    queryKey: ['ranking', vacancyId, 'applicant-count'],
    queryFn: ({ signal }) => request<RankingPage>(`/vacancies/${vacancyId}/ranking?mode=all&limit=1`, { signal }),
    enabled: vacancy.isSuccess,
    select: (page) => page.total_matching,
  });

  const saveDraft = useMutation({
    mutationFn: ({ criteria, expectedRevision }: { criteria: Criterion[]; expectedRevision: number }) =>
      request<CriteriaRead>(`/vacancies/${vacancyId}/criteria/draft`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ criteria, expected_revision: expectedRevision }),
      }),
    onMutate: () => setCriteriaMessage(null),
    onSuccess: async () => {
      setConflict(false);
      setPopulatedProposals(null);
      setCriteriaMessage('Criteria draft saved.');
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      await queryClient.invalidateQueries({ queryKey: ['vacancy', vacancyId] });
    },
    onError: (failure) => {
      if (isConflict(failure)) setConflict(true);
    },
  });

  const approve = useMutation({
    mutationFn: ({ criteria, expectedRevision }: { criteria: Criterion[]; expectedRevision: number }) =>
      request<CriteriaRead>(`/vacancies/${vacancyId}/criteria/draft/approve`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ criteria, expected_revision: expectedRevision }),
      }),
    onMutate: () => setCriteriaMessage(null),
    onSuccess: async () => {
      setConflict(false);
      setPopulatedProposals(null);
      setCriteriaMessage('Criteria are active. Ranking updates automatically.');
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      await queryClient.invalidateQueries({ queryKey: ['vacancy', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['match', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['match-status', vacancyId] });
      notifyWorkspaceSync('criteria-approved');
    },
    onError: (failure) => {
      if (isConflict(failure)) setConflict(true);
    },
  });

  const attach = useMutation({
    mutationFn: (candidateId: string) =>
      request<ApplicationRead>(`/vacancies/${vacancyId}/applications`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ candidate_id: candidateId }),
      }),
    onSuccess: () => {
      setManualMessage('Candidate attached to this vacancy.');
      void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['candidates'] });
      void queryClient.invalidateQueries({ queryKey: ['vacancy-applicant-counts'] });
    },
    onMutate: () => setManualMessage(null),
  });

  const createAndAttach = useMutation({
    mutationFn: () =>
      request<ApplicationRead>(`/vacancies/${vacancyId}/applications/new-candidate`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ display_name: newCandidate }),
      }),
    onSuccess: (application) => {
      setNewCandidate('');
      setSelectedCandidate(application.candidate_id);
      setManualMessage('Candidate created and attached to this vacancy.');
      void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['candidates'] });
      void queryClient.invalidateQueries({ queryKey: ['vacancy-applicant-counts'] });
    },
    onMutate: () => setManualMessage(null),
  });

  const data = vacancy.data;
  const tabLabel = tab[0].toUpperCase() + tab.slice(1);
  const approvedCriteria = data?.active_criteria?.criteria ?? [];
  const requiredCount = approvedCriteria.filter(({ priority }) => priority === 'mandatory').length;
  const maximumScore = approvedCriteria.reduce((total, { weight }) => total + weight, 0);
  const progressMetrics = [
    { label: 'Applicants', value: applicantSummary.data, detail: 'Total' },
    { label: 'Ranked', value: overview.data?.counts.ranked, detail: 'Scored' },
    { label: 'Processing', value: overview.data?.counts.processing, detail: 'In the queue' },
    { label: 'Shortlisted', value: shortlistSummary.data?.total_matching, detail: 'Reviewed' },
  ];
  const draftCriteria = data?.latest_draft?.criteria ?? data?.active_criteria?.criteria ?? [];
  const attachedCandidateIds = new Set(
    (attachedRanking.data?.applicants ?? []).map((applicant) => applicant.candidate_id),
  );
  const allCandidates = candidates.data ?? [];
  const candidatesLoading = candidates.isPending || attachedRanking.isPending;
  const availableCandidates = attachedRanking.isPending
    ? []
    : attachedRanking.isSuccess
      ? allCandidates.filter((candidate) => !attachedCandidateIds.has(candidate.id))
      : allCandidates;
  const activeCandidate = availableCandidates.some((candidate) => candidate.id === selectedCandidate)
    ? selectedCandidate
    : availableCandidates[0]?.id ?? '';
  const editorKey = data?.latest_draft ? `${data.latest_draft.id}:${data.latest_draft.revision}` : `initial:${data?.active_criteria?.id ?? 'none'}`;

  return (
    <WorkspacePage breadcrumbs={[
      { label: 'Vacancies', href: '/vacancies' },
      { label: data?.title ?? 'Vacancy', href: data ? vacancyHref(vacancyId, { tab: 'overview' }) : undefined },
      ...(data ? [{ label: tabLabel }] : []),
    ]}>
      <div className="vacancy-workspace">
        <header className="page-header">
          <div>
            <h1 className="min-w-0 [overflow-wrap:anywhere]">{data?.title ?? 'Vacancy'}</h1>
            {data && <p>Evaluate applicants against the vacancy’s approved criteria.</p>}
          </div>
          {data && tab === 'overview' && (
            <Button type="button" variant="outline" onClick={() => { setDescriptionMessage(null); setEditDescription(true); }}>
              <Pencil className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Edit vacancy
            </Button>
          )}
          {data && tab === 'criteria' && <div className="action-row" ref={setCriteriaActions} />}
          {data && tab === 'applicants' && (
            <div className="action-row">
              <Button type="button" variant="outline" aria-haspopup="dialog" onClick={() => { setManualMessage(null); setManual(true); }}>
                <Plus className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Add a candidate manually
              </Button>
              <Button ref={uploadButtonRef} type="button" aria-expanded={pickerOpen} onClick={() => setPickerOpen(true)}>
                <Upload className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Upload CVs
              </Button>
            </div>
          )}
        </header>
        {data && (
          <div className="workspace-summary">
            <WorkspaceStatus tone={data.status === 'open' ? 'good' : undefined}>{data.status === 'open' ? 'Open' : 'Closed'}</WorkspaceStatus>
            <span>Criteria <strong>{data.active_criteria ? `Version ${data.active_criteria.ordinal} active` : 'Needed'}</strong></span>
            <span>Applicants <strong className="tabular-nums">{applicantSummary.data ?? (applicantSummary.isPending ? '…' : '—')}</strong></span>
            <span>Created <strong>{formatDisplayDate(data.created_at)}</strong></span>
          </div>
        )}
      {!data && vacancy.isPending && <p role="status" className="feedback">Loading vacancy…</p>}
      {vacancy.isError && (
        <div className="action-row mb-4">
          {vacancy.error instanceof ApiError && vacancy.error.status === 404 ? (
            <>
              <p role="alert" className="feedback feedback-error">This vacancy is unavailable.</p>
              <Link href="/vacancies" className="text-link inline-flex items-center max-md:min-h-11">Return to vacancies</Link>
            </>
          ) : (
            <>
              <p role="alert" className="feedback feedback-error">The vacancy could not be loaded.</p>
              <Button variant="outline" disabled={vacancy.isFetching} onClick={() => vacancy.refetch()}>Retry vacancy</Button>
              <Link href="/vacancies" className="text-link inline-flex items-center max-md:min-h-11">Return to vacancies</Link>
            </>
          )}
        </div>
      )}
      {conflict && (
        <div className="action-row mb-4">
          <p role="alert" className="feedback feedback-error">This vacancy changed. Reload the latest version before saving.</p>
          <Button variant="outline" onClick={() => window.location.reload()}>Reload</Button>
        </div>
      )}
      {data && (
        <Tabs.Root value={tab} onValueChange={(value) => { if (typeof value === 'string') setTab(value as VacancyTab); }}>
          <Tabs.List ref={tabList} aria-label="Vacancy workspace" className="vacancy-tabs">
            {(['Overview', 'Criteria', 'Applicants', 'Shortlist'] as const).map((name) => {
              const count = name === 'Applicants' ? applicantSummary.data : name === 'Shortlist' ? shortlistSummary.data?.total_matching : undefined;
              return (
                <Tabs.Tab className="vacancy-tab" data-tab={name.toLowerCase()} key={name} value={name.toLowerCase()} aria-label={name}>
                  {name}{count !== undefined && <span className="ml-1 text-secondary" aria-hidden="true">{count}</span>}
                </Tabs.Tab>
              );
            })}
          </Tabs.List>

          <Tabs.Panel value="overview" keepMounted>
            {descriptionMessage && !editDescription && (
              <p role="status" className="feedback feedback-success mb-4">{descriptionMessage}</p>
            )}
            <div className="workspace-split">
              <div className="section-stack">
                <section aria-labelledby="description-title">
                  <h2 id="description-title" className="section-header">Job description</h2>
                  <div className="workspace-card workspace-section">
                    <h3 className="mb-3">{data.title}</h3>
                    {data.description ? (
                      <FormattedJobDescription text={data.description} />
                    ) : (
                      <p className="text-secondary">No job description has been added.</p>
                    )}
                  </div>
                  <VacancyDescriptionForm
                    key={JSON.stringify([data.id, data.title, data.description_revision])}
                    vacancy={data}
                    open={editDescription && tab === 'overview'}
                    onClose={() => setEditDescription(false)}
                    onConflict={() => setConflict(true)}
                    onSaved={setDescriptionMessage}
                    savedMessage={descriptionMessage}
                  />
                </section>
                <section aria-labelledby="overview-progress">
                  <h2 id="overview-progress" className="section-header">Applicant progress</h2>
                  <div className="metric-strip">
                    {progressMetrics.map(({ label, value, detail }) => (
                      <div key={label}>
                        <p className="metadata">{label}</p>
                        <strong className="metric-value">{value ?? '—'}</strong>
                        <p className="metadata">{detail}</p>
                      </div>
                    ))}
                  </div>
                  {overview.data && <div className="mt-3"><RankingProgress ranking={overview.data} /></div>}
                  {overview.isPending && <p role="status" className="metadata mt-3">Loading progress…</p>}
                  {overview.isError && (
                    <div className="action-row mt-3">
                      <p role="alert" className="feedback feedback-error">Applicant progress could not be loaded.</p>
                      <Button variant="outline" disabled={overview.isFetching} onClick={() => overview.refetch()}>Retry progress</Button>
                    </div>
                  )}
                  {overview.data && (overview.data.counts.needs_file > 0 || (overview.data.counts.extraction_failed ?? 0) > 0) && (
                    <div className="action-row mt-3">
                      {overview.data.counts.needs_file > 0 && (
                        <Link href={vacancyHref(vacancyId, { tab: 'applicants', filter: 'needs_file' })} className={buttonVariants({ variant: 'outline' })}>Review uploads</Link>
                      )}
                      {(overview.data.counts.extraction_failed ?? 0) > 0 && (
                        <Link href={vacancyHref(vacancyId, { tab: 'applicants', filter: 'extraction_failed' })} className={buttonVariants({ variant: 'outline' })}>Review failed extractions</Link>
                      )}
                    </div>
                  )}
                </section>
              </div>
              <div className="section-stack">
                <section aria-labelledby="overview-evaluation">
                  <h2 id="overview-evaluation" className="section-header">Evaluation setup</h2>
                  <div className="workspace-card workspace-section">
                    <div className="workspace-kv"><span>Active version</span><strong>{data.active_criteria ? `Version ${data.active_criteria.ordinal}` : 'Not configured'}</strong></div>
                    <div className="workspace-kv"><span>Criteria</span><strong>{approvedCriteria.length} total · {requiredCount} required</strong></div>
                    <div className="workspace-kv"><span>Maximum score</span><strong>{maximumScore} points</strong></div>
                    {data.latest_draft && <p className="metadata">Unpublished draft pending activation.</p>}
                    <Button className="mt-4" variant="link" onClick={() => openTab('criteria')}>
                      <ArrowRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Manage criteria
                    </Button>
                  </div>
                </section>
                <section aria-labelledby="next-steps">
                  <h2 id="next-steps" className="section-header">Next steps</h2>
                  <div>
                    <div className="workspace-task">
                      <span className="workspace-task-icon"><Upload className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /></span>
                      <div><strong>Add applicants</strong><p className="metadata">Upload CVs or attach existing candidates</p></div>
                      <Button variant="ghost" onClick={() => { setPickerOpen(true); openTab('applicants'); }}>Upload</Button>
                    </div>
                    <div className="workspace-task">
                      <span className="workspace-task-icon"><Users className="size-[17px] text-primary" strokeWidth={1.6} aria-hidden="true" /></span>
                      <div><strong>Review matches</strong><p className="metadata">Inspect evidence before shortlisting</p></div>
                      <Button variant="ghost" onClick={() => openTab('applicants')}>View applicants</Button>
                    </div>
                  </div>
                </section>
                <section className="border-t border-border pt-3" aria-labelledby="vacancy-removal-title">
                  <h2 id="vacancy-removal-title" className="mb-2">Vacancy removal</h2>
                  <p className="metadata mb-2">Permanently remove this vacancy and its evaluation records. Candidate profiles and CVs remain available.</p>
                  <Button type="button" variant="destructive" onClick={() => setConfirmDelete(true)}>
                    <Trash2 className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Delete vacancy
                  </Button>
                </section>
              </div>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="criteria" keepMounted>
            <div className="workspace-split">
              <section className="grid gap-3" aria-labelledby="criteria-draft-title">
                {data.status === 'closed' && <p className="metadata">Reopen the vacancy to edit or activate criteria.</p>}
                <CriteriaEditor
                  key={editorKey} initial={draftCriteria} expectedRevision={data.revision}
                  actionsContainer={tab === 'criteria' ? criteriaActions : null}
                  hasActiveCriteria={Boolean(data.active_criteria)}
                  disabled={data.status !== 'open'} saving={saveDraft.isPending || approve.isPending} error={null}
                  onSave={async (criteria, expectedRevision) => { await saveDraft.mutateAsync({ criteria, expectedRevision }); }}
                  onApprove={async (criteria, expectedRevision) => { await approve.mutateAsync({ criteria, expectedRevision }); }}
                  descriptionRevision={data.description_revision} populatedProposals={populatedProposals}
                  onPopulatedProposalsConsumed={() => setPopulatedProposals(null)}
                />
                {criteriaMessage && <p role="status" className="feedback feedback-success">{criteriaMessage}</p>}
              </section>

              <div className="section-stack">
                <section aria-labelledby="active-criteria">
                  <h2 id="active-criteria" className="section-header">
                    Active criteria{data.active_criteria && <span className="sr-only"> · Version {data.active_criteria.ordinal}</span>}
                  </h2>
                  <div className="workspace-card workspace-section">
                    {data.active_criteria ? (
                      <>
                        <WorkspaceStatus tone="good">Version {data.active_criteria.ordinal} active</WorkspaceStatus>
                        <ul className="mt-3">
                          {approvedCriteria.map((criterion) => (
                            <li className="workspace-kv" key={criterion.id}>
                              <div>
                                <p>{criterion.name}</p>
                                {criterionSummary(criterion) !== criterion.name && <p className="metadata">{criterionSummary(criterion)}</p>}
                                <p className="metadata">{criterion.priority === 'mandatory' ? 'Required' : criterion.priority === 'preferred' ? 'Preferred' : 'Optional'}</p>
                              </div>
                              <strong className="shrink-0 tabular-nums">{criterion.weight} pts</strong>
                            </li>
                          ))}
                          <li className="workspace-kv"><strong>Total weight</strong><strong className="tabular-nums">{maximumScore} pts</strong></li>
                        </ul>
                      </>
                    ) : <p className="text-secondary">No active criteria. Apply a draft to start ranking CVs.</p>}
                  </div>
                </section>
                <section>
                  <h2 className="section-header">How scoring works</h2>
                  <p className="text-secondary">Applicants are evaluated against each approved criterion using evidence from their CV. The score reflects the evidence available for these criteria.</p>
                </section>
                <CriteriaSuggestions
                  vacancyId={vacancyId} description={data.description} descriptionRevision={data.description_revision}
                  disabled={data.status !== 'open'} unconfigured={!settings.data?.llm.ready} onCopyToEditor={setPopulatedProposals}
                  actionsContainer={tab === 'criteria' ? criteriaActions : null}
                />
              </div>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="applicants" keepMounted>
            <div className="grid gap-4">
              <h2 ref={applicantsHeadingRef} tabIndex={-1} className="sr-only">Applicants</h2>
              {manual && tab === 'applicants' && (
                <WorkspaceDialog label="Add a candidate manually" onClose={() => setManual(false)} dismissible={!attach.isPending && !createAndAttach.isPending}>
                  <WorkspaceDialogHeader
                    title="Add a candidate manually"
                    description="Attach an existing workspace candidate or create a new manual applicant."
                    disabled={attach.isPending || createAndAttach.isPending}
                  />
                  <section className="grid gap-4 px-[22px] py-5" aria-label="Manual candidate intake">
                    {data.status === 'closed' && <p className="metadata">Reopen the vacancy to add candidates.</p>}
                    <div className="grid gap-4 md:grid-cols-2">
                      <div className="grid content-start justify-items-start gap-2">
                        <label className="field-label" htmlFor="attach-candidate">Candidate</label>
                        <select
                          id="attach-candidate"
                          className={inputClass}
                          value={activeCandidate}
                          onChange={(event) => setSelectedCandidate(event.target.value)}
                          disabled={candidatesLoading || availableCandidates.length === 0 || data.status !== 'open'}
                        >
                          {candidatesLoading ? (
                            <option value="">Loading candidates…</option>
                          ) : availableCandidates.length === 0 ? (
                            <option value="">
                              {allCandidates.length > 0 ? 'All existing candidates are attached' : 'No existing candidates'}
                            </option>
                          ) : (
                            (() => {
                              const nameCounts = new Map<string, number>();
                              for (const c of availableCandidates) {
                                nameCounts.set(c.display_name, (nameCounts.get(c.display_name) ?? 0) + 1);
                              }
                              return availableCandidates.map((candidate) => {
                                const duplicate = (nameCounts.get(candidate.display_name) ?? 0) > 1;
                                const label = duplicate
                                  ? `${candidate.display_name} · ${formatShortDisplayDate(candidate.created_at)} · ${candidate.id.slice(0, 8)}`
                                  : candidate.display_name;
                                return <option key={candidate.id} value={candidate.id}>{label}</option>;
                              });
                            })()
                          )}
                        </select>
                        {candidates.isPending && <p role="status">Loading candidates…</p>}
                        {candidates.isError && (
                          <div className="action-row">
                            <p role="alert" className="feedback feedback-error">Candidate selection is unavailable.</p>
                            <Button variant="outline" disabled={candidates.isFetching} onClick={() => candidates.refetch()}>Retry candidates</Button>
                          </div>
                        )}
                        <Button type="button" variant="outline" disabled={attach.isPending || createAndAttach.isPending || activeCandidate === '' || data.status !== 'open'} onClick={() => attach.mutate(activeCandidate)}>
                          {attach.isPending ? 'Attaching…' : 'Attach candidate'}
                        </Button>
                        {attach.isError && <p role="alert" className="feedback feedback-error">{attach.error.message}</p>}
                      </div>
                      <form
                        className="grid content-start justify-items-start gap-2"
                        aria-label="Create candidate"
                        onSubmit={(event) => {
                          event.preventDefault();
                          if (data.status === 'open' && newCandidate.trim() && !createAndAttach.isPending && !attach.isPending) createAndAttach.mutate();
                        }}
                      >
                        <label className="field-label" htmlFor="new-candidate-name">New candidate name</label>
                        <input id="new-candidate-name" className={inputClass} value={newCandidate} maxLength={200} placeholder="e.g. Jordan Blake" onChange={(event) => setNewCandidate(event.target.value)} disabled={data.status !== 'open'} />
                        <Button type="submit" disabled={createAndAttach.isPending || attach.isPending || !newCandidate.trim() || data.status !== 'open'}>
                          {createAndAttach.isPending ? 'Creating…' : 'Create and attach'}
                        </Button>
                        {createAndAttach.isError && <p role="alert" className="feedback feedback-error">{createAndAttach.error.message}</p>}
                      </form>
                    </div>
                    {manualMessage && <p role="status" className="feedback feedback-success">{manualMessage}</p>}
                  </section>
                  <WorkspaceDialogFooter>
                    <Dialog.Close render={<Button type="button" variant="outline" disabled={attach.isPending || createAndAttach.isPending} />}>
                      Done
                    </Dialog.Close>
                  </WorkspaceDialogFooter>
                </WorkspaceDialog>
              )}

              <RankingWorkspace
                vacancyId={vacancyId}
                vacancyTitle={data.title}
                closed={data.status === 'closed'}
                enabled={tab === 'applicants'}
                initialFilter={vacancyLocation.filter}
                onClearFilter={() => {
                  router.replace(
                    vacancyHref(vacancyId, { tab: 'applicants', applicationId: vacancyLocation.applicationId }),
                    { scroll: false },
                  );
                }}
                directApplicationId={tab === 'applicants' ? vacancyLocation.applicationId : undefined}
                onOpenDirectApplication={(applicationId) => {
                  router.replace(
                    vacancyHref(vacancyId, { tab: 'applicants', filter: vacancyLocation.filter, applicationId }),
                    { scroll: false },
                  );
                }}
                onCloseDirectApplication={() => {
                  router.replace(
                    vacancyHref(vacancyId, { tab: 'applicants', filter: vacancyLocation.filter }),
                    { scroll: false },
                  );
                }}
                applicantsHeadingRef={applicantsHeadingRef}
                onSetCriteria={() => openTab('criteria')}
              />

              <UploadPanel
                vacancyId={vacancyId}
                disabled={data.status !== 'open'}
                llmReady={settings.data?.llm.ready === true}
                pickerOpen={pickerOpen}
                onClosePicker={() => setPickerOpen(false)}
                returnFocusRef={uploadButtonRef}
                onUploadSuccess={() => {
                  void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
                  void queryClient.invalidateQueries({ queryKey: ['candidates'] });
                  void queryClient.invalidateQueries({ queryKey: ['vacancy-applicant-counts'] });
                }}
              >
                {demo.data?.vacancy_id === vacancyId && (
                  <details>
                    <summary className="min-h-8 font-medium">Synthetic demo CVs</summary>
                    <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
                      {demo.data.cv_filenames.map((filename) => (
                        <li key={filename}>
                          <a className="text-link inline-flex items-center max-md:min-h-11" href={`/api/v1/demo/software-engineer/cvs/${encodeURIComponent(filename)}`} download>{filename}</a>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </UploadPanel>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="shortlist" keepMounted>
            <RankingWorkspace
              vacancyId={vacancyId}
              vacancyTitle={data.title}
              closed={data.status === 'closed'}
              enabled={tab === 'shortlist'}
              shortlist
              directApplicationId={tab === 'shortlist' ? vacancyLocation.applicationId : undefined}
              onOpenDirectApplication={(applicationId) => {
                router.replace(
                  vacancyHref(vacancyId, { tab: 'shortlist', applicationId }),
                  { scroll: false },
                );
              }}
              onCloseDirectApplication={() => {
                router.replace(
                  vacancyHref(vacancyId, { tab: 'shortlist' }),
                  { scroll: false },
                );
              }}
              onOpenApplicants={() => openTab('applicants')}
            />
          </Tabs.Panel>
        </Tabs.Root>
      )}
      {confirmDelete && data && (
        <DeleteVacancyDialog
          vacancy={{ id: data.id, title: data.title }}
          onClose={() => setConfirmDelete(false)}
          onDeleted={(deleted) => {
            setConfirmDelete(false);
            router.replace(`/vacancies?deleted=${encodeURIComponent(deleted.title)}`);
          }}
        />
      )}
      </div>
    </WorkspacePage>
  );
}

export default function VacancyWorkspacePage() {
  return (
    <Suspense
      fallback={
        <WorkspacePage breadcrumbs={[{ label: 'Vacancies', href: '/vacancies' }, { label: 'Vacancy' }]}>
          <p role="status" className="feedback">Loading vacancy…</p>
        </WorkspacePage>
      }
    >
      <VacancyWorkspaceContent />
    </Suspense>
  );
}
