'use client';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useRef, useState } from 'react';
import { Tabs } from '@base-ui/react/tabs';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { CriteriaEditor } from '@/components/criteria-editor';
import { CriteriaSuggestions } from '@/components/criteria-suggestions';
import { UploadPanel } from '@/components/upload-panel';
import { RankingWorkspace, RankingProgress, useRanking } from '@/components/ranking-workspace';
import { ApiError, request, requestAll } from '@/lib/api';

type VacancyRead = components['schemas']['VacancyRead'];
type CriteriaRead = components['schemas']['CriteriaRead'];
type ProposedCriterion = components['schemas']['ProposedCriterion'];
type CandidateRead = components['schemas']['CandidateRead'];
type ApplicationRead = components['schemas']['ApplicationRead'];
type SettingsRead = components['schemas']['SettingsRead'];
type DemoRead = components['schemas']['DemoRead'];
type Criterion = CriteriaRead['criteria'][number];

const inputClass = 'field';

function isConflict(failure: unknown): boolean {
  return failure instanceof ApiError && failure.code === 'stale_revision';
}

function VacancyDescriptionForm({
  vacancy,
  onConflict,
  onSaved,
  savedMessage,
}: {
  vacancy: VacancyRead;
  onConflict: () => void;
  onSaved: (msg: string | null) => void;
  savedMessage: string | null;
}) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(vacancy.title);
  const [description, setDescription] = useState(vacancy.description);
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
    },
    onError: (failure) => {
      if (isConflict(failure)) onConflict();
    },
  });
  const busy = save.isPending || changeStatus.isPending;
  return (
    <form
      className="grid gap-3"
      aria-label="Vacancy description"
      onSubmit={(event) => {
        event.preventDefault();
        if (!busy) save.mutate();
      }}
    >
      <div className="grid gap-1">
        <label className="field-label" htmlFor="detail-title">Vacancy title</label>
        <input id="detail-title" className={inputClass} value={title} maxLength={200} disabled={busy} onChange={(event) => setTitle(event.target.value)} required />
      </div>
      <div className="grid gap-1">
        <label className="field-label" htmlFor="detail-description">Description</label>
        <textarea id="detail-description" className={inputClass} rows={5} value={description} maxLength={20000} disabled={busy} onChange={(event) => setDescription(event.target.value)} />
        <p className="text-xs text-secondary">Apply any changes to ranking requirements on the Criteria tab.</p>
      </div>
      {savedMessage && <p role="status" className="feedback feedback-success">{savedMessage}</p>}
      {save.isError && <p role="alert" className="feedback feedback-error">{save.error.message}</p>}
      {changeStatus.isSuccess && (
        <p role="status" className="feedback feedback-success">
          {changeStatus.data.status === 'open' ? 'Vacancy reopened.' : 'Vacancy closed.'}
        </p>
      )}
      {changeStatus.isError && <p role="alert" className="feedback feedback-error">{changeStatus.error.message}</p>}
      <div className="action-row">
        <Button
          type="submit"
          aria-label="Save description"
          disabled={busy || title.trim() === ''}
        >
          {save.isPending ? 'Saving…' : 'Save description'}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={busy}
          onClick={() => {
            if (vacancy.status === 'closed' || window.confirm('Close this vacancy? You can reopen it at any time.')) {
              changeStatus.mutate();
            }
          }}
        >
          {changeStatus.isPending ? 'Updating status…' : vacancy.status === 'open' ? 'Close vacancy' : 'Reopen vacancy'}
        </Button>
      </div>
    </form>
  );
}

function criterionSummary(criterion: Criterion): string {
  switch (criterion.evaluation_strategy) {
    case 'skill_presence':
      return skillSummary(criterion.evaluation_config);
    case 'skill_context': {
      const terms = criterion.evaluation_config.evidence_terms ?? [];
      return [skillSummary(criterion.evaluation_config), ...terms.map((group) => group.join(' / '))].join(' · ');
    }
    case 'work_evidence':
      return criterion.evaluation_config.requirement;
    case 'qualification':
    case 'certification':
      return criterion.evaluation_config.accepted_names.join(', ');
    case 'total_work_experience':
      return `${criterion.evaluation_config.minimum_months} months · ${criterion.evaluation_config.accepted_work_types.join(', ')}`;
    case 'role_relevant_experience':
      return `${criterion.evaluation_config.minimum_months} months · ${criterion.evaluation_config.accepted_roles.join(', ')}`;
    case 'industry_specific_experience':
      return `${criterion.evaluation_config.minimum_months} months · ${criterion.evaluation_config.accepted_industries.join(', ')}`;
    case 'skill_specific_experience':
      return `${criterion.evaluation_config.minimum_months} months · ${skillSummary(criterion.evaluation_config)}`;
  }
}

function skillSummary(config: { skill: string; alternative_skills?: string[] }): string {
  return [config.skill, ...(config.alternative_skills ?? [])].join(' or ');
}

export default function VacancyWorkspacePage() {
  const params = useParams<{ id: string }>();
  const vacancyId = params.id;
  const queryClient = useQueryClient();
  const [tab, setTab] = useState('applicants');
  const tabList = useRef<HTMLDivElement>(null);
  function openTab(next: 'applicants' | 'criteria') {
    setTab(next);
    tabList.current?.querySelector<HTMLButtonElement>(`[data-tab="${next}"]`)?.focus();
  }
  const [manual, setManual] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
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
  const overview = useRanking(vacancyId, 'top', '', 0, tab === 'overview' && vacancy.isSuccess);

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
    },
    onMutate: () => setManualMessage(null),
  });

  const data = vacancy.data;
  const draftCriteria = data?.latest_draft?.criteria ?? data?.active_criteria?.criteria ?? [];
  const candidateList = candidates.data ?? [];
  const activeCandidate = candidateList.some((candidate) => candidate.id === selectedCandidate)
    ? selectedCandidate
    : candidateList[0]?.id ?? '';
  const editorKey = data?.latest_draft ? `${data.latest_draft.id}:${data.latest_draft.revision}` : `initial:${data?.active_criteria?.id ?? 'none'}`;

  return (
    <div className="vacancy-workspace">
      <div className="breadcrumbs"><Link href="/vacancies">Vacancies</Link></div>
      <header className="page-header">
        <h1>{data?.title ?? 'Vacancy'}</h1>
        {data && (
          <span className={`badge ${data.status === 'open' ? 'bg-success-soft text-success' : 'bg-muted text-secondary'}`}>
            {data.status === 'open' ? 'Open' : 'Closed'}
          </span>
        )}
      </header>
      {!data && vacancy.isPending && <p role="status" className="feedback">Loading vacancy…</p>}
      {vacancy.isError && (
        <div className="action-row mb-4">
          {vacancy.error instanceof ApiError && vacancy.error.status === 404 ? (
            <>
              <p role="alert" className="feedback feedback-error">This vacancy is unavailable.</p>
              <Link href="/vacancies" className="text-link">Return to vacancies</Link>
            </>
          ) : (
            <>
              <p role="alert" className="feedback feedback-error">The vacancy could not be loaded.</p>
              <Button variant="outline" disabled={vacancy.isFetching} onClick={() => vacancy.refetch()}>Retry vacancy</Button>
            </>
          )}
        </div>
      )}
      {conflict && (
        <div className="action-row mb-4">
          <p role="alert" className="feedback feedback-error">This vacancy changed. Reload the latest version before saving.</p>
          <Button variant="outline" onClick={() => location.reload()}>Reload</Button>
        </div>
      )}
      {data && (
        <Tabs.Root value={tab} onValueChange={(value) => { if (typeof value === 'string') setTab(value); }}>
          <Tabs.List ref={tabList} aria-label="Vacancy workspace" className="mb-5 flex flex-wrap gap-1 border-b border-border">
            {['Overview', 'Criteria', 'Applicants', 'Shortlist'].map((name) => (
              <Tabs.Tab className="vacancy-tab" data-tab={name.toLowerCase()} key={name} value={name.toLowerCase()}>{name}</Tabs.Tab>
            ))}
          </Tabs.List>

          <Tabs.Panel value="overview" keepMounted>
            <div className="workspace-split">
              <section className="workspace-card workspace-section grid gap-3" aria-labelledby="description-title">
                <h2 id="description-title">Job description</h2>
                <VacancyDescriptionForm
                  key={JSON.stringify([data.id, data.title, data.description_revision])}
                  vacancy={data}
                  onConflict={() => setConflict(true)}
                  onSaved={setDescriptionMessage}
                  savedMessage={descriptionMessage}
                />
              </section>
              <section className="workspace-card workspace-section grid gap-3" aria-labelledby="overview-progress">
                <h2 id="overview-progress">Applicant progress</h2>
                {overview.data && <RankingProgress ranking={overview.data} />}
                {overview.isPending && <p role="status">Loading progress…</p>}
                {overview.isError && (
                  <div className="grid justify-items-start gap-2">
                    <p role="alert" className="feedback feedback-error">Applicant progress could not be loaded.</p>
                    <Button variant="outline" disabled={overview.isFetching} onClick={() => overview.refetch()}>Retry progress</Button>
                  </div>
                )}
                <div className="action-row">
                  {data.status === 'open' && !data.active_criteria && <Button onClick={() => openTab('criteria')}>Set criteria to start ranking</Button>}
                  <Button variant={data.active_criteria ? 'default' : 'outline'} onClick={() => openTab('applicants')}>
                    {data.active_criteria ? 'View applicants' : 'Open applicants'}
                  </Button>
                </div>
              </section>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="criteria" keepMounted>
            <div className="workspace-split criteria-split">
              <section className="workspace-card workspace-section grid gap-3" aria-labelledby="criteria-draft-title">
                <h2 id="criteria-draft-title">Criteria draft</h2>
                {data.status === 'closed' && <p className="metadata">Reopen the vacancy to edit or activate criteria.</p>}
                <CriteriaEditor
                  key={editorKey} initial={draftCriteria} expectedRevision={data.revision}
                  disabled={data.status !== 'open'} saving={saveDraft.isPending || approve.isPending} error={null}
                  onSave={async (criteria, expectedRevision) => { await saveDraft.mutateAsync({ criteria, expectedRevision }); }}
                  onApprove={async (criteria, expectedRevision) => { await approve.mutateAsync({ criteria, expectedRevision }); }}
                  descriptionRevision={data.description_revision} populatedProposals={populatedProposals}
                  onPopulatedProposalsConsumed={() => setPopulatedProposals(null)}
                />
                {criteriaMessage && <p role="status" className="feedback feedback-success">{criteriaMessage}</p>}
              </section>

              <div className="grid gap-4">
                <section className="workspace-card workspace-section grid gap-3" aria-labelledby="active-criteria">
                  <h2 id="active-criteria">Active criteria{data.active_criteria ? ` · Version ${data.active_criteria.ordinal}` : ''}</h2>
                  {data.active_criteria ? (
                    <ul className="divide-y divide-border border-t border-border">
                      {data.active_criteria.criteria.map((criterion) => (
                        <li key={criterion.id} className="grid gap-1 py-2">
                          <strong>{criterion.name}</strong>
                          <p className="text-secondary">{criterionSummary(criterion)}</p>
                          <p className="metadata">{criterion.priority === 'mandatory' ? 'Required' : criterion.priority === 'preferred' ? 'Preferred' : 'Optional'} · {criterion.weight} points</p>
                        </li>
                      ))}
                    </ul>
                  ) : <p className="text-secondary">No active criteria. Apply a draft to start ranking CVs.</p>}
                </section>
                <section className="workspace-card workspace-section grid gap-3" aria-labelledby="suggestions-title">
                  <h2 id="suggestions-title">Suggestions from job description</h2>
                  <CriteriaSuggestions
                    vacancyId={vacancyId} description={data.description} descriptionRevision={data.description_revision}
                    disabled={data.status !== 'open'} unconfigured={!settings.data?.llm.ready} onCopyToEditor={setPopulatedProposals}
                  />
                </section>
              </div>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="applicants" keepMounted>
            <div className="grid gap-3">
              <div className="section-header mb-0">
                <h2>Applicants</h2>
                <div className="action-row">
                  <Button type="button" variant="outline" aria-expanded={manual} aria-controls="manual-candidate" onClick={() => setManual(!manual)}>
                    {manual ? 'Close manual intake' : 'Add a candidate manually'}
                  </Button>
                  <Button type="button" variant={pickerOpen ? 'outline' : 'default'} aria-expanded={pickerOpen} aria-controls="cv-upload-panel" onClick={() => setPickerOpen(!pickerOpen)}>
                    {pickerOpen ? 'Close upload picker' : 'Upload CVs'}
                  </Button>
                </div>
              </div>
              <section id="manual-candidate" hidden={!manual} className="workspace-card workspace-section grid gap-3" aria-label="Manual candidate intake">
                <h3>Add a candidate manually</h3>
                {data.status === 'closed' && <p className="metadata">Reopen the vacancy to add candidates.</p>}
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="grid content-start justify-items-start gap-2">
                    <label className="field-label" htmlFor="attach-candidate">Candidate</label>
                    <select id="attach-candidate" className={inputClass} value={activeCandidate} onChange={(event) => setSelectedCandidate(event.target.value)} disabled={candidateList.length === 0 || data.status !== 'open'}>
                      {candidateList.map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.display_name}</option>)}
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
                    <input id="new-candidate-name" className={inputClass} value={newCandidate} maxLength={200} onChange={(event) => setNewCandidate(event.target.value)} disabled={data.status !== 'open'} />
                    <Button type="submit" disabled={createAndAttach.isPending || attach.isPending || !newCandidate.trim() || data.status !== 'open'}>
                      {createAndAttach.isPending ? 'Creating…' : 'Create and attach'}
                    </Button>
                    {createAndAttach.isError && <p role="alert" className="feedback feedback-error">{createAndAttach.error.message}</p>}
                  </form>
                </div>
                {manualMessage && <p role="status" className="feedback feedback-success">{manualMessage}</p>}
              </section>

              <UploadPanel
                vacancyId={vacancyId} disabled={data.status !== 'open'} llmReady={settings.data?.llm.ready === true}
                pickerOpen={pickerOpen}
                onUploadSuccess={() => {
                  void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
                  void queryClient.invalidateQueries({ queryKey: ['candidates'] });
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

              <RankingWorkspace
                vacancyId={vacancyId} closed={data.status === 'closed'} enabled={tab === 'applicants'}
                onSetCriteria={() => openTab('criteria')}
              />
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="shortlist">
            <RankingWorkspace vacancyId={vacancyId} closed={data.status === 'closed'} shortlist onOpenApplicants={() => openTab('applicants')} />
          </Tabs.Panel>
        </Tabs.Root>
      )}
    </div>
  );
}
