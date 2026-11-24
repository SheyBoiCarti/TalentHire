'use client';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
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

const inputClass = 'w-full rounded-md border border-[#dce2d9] bg-white px-3 py-2 text-sm outline-none focus:border-[#53816e]';

function isConflict(failure: unknown): boolean {
  return failure instanceof ApiError && failure.code === 'stale_revision';
}

function VacancyDescriptionForm({
  vacancy,
  onConflict,
  onSaved,
}: {
  vacancy: VacancyRead;
  onConflict: () => void;
  onSaved?: (msg: string) => void;
}) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(vacancy.title);
  const [description, setDescription] = useState(vacancy.description);
  const [message, setMessage] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      request<VacancyRead>(`/vacancies/${vacancy.id}`, {
        method: 'PATCH',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ title, description, expected_revision: vacancy.revision }),
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(['vacancy', vacancy.id], updated);
      if (onSaved) {
        onSaved('Vacancy saved.');
      } else {
        setMessage('Vacancy saved.');
      }
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      void queryClient.invalidateQueries({ queryKey: ['vacancy-suggestions', vacancy.id] });
    },
    onError: (failure) => {
      if (isConflict(failure)) onConflict();
      setMessage(failure instanceof ApiError ? failure.message : 'Saving the vacancy failed.');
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
      setMessage(updated.status === 'open' ? 'Vacancy reopened.' : 'Vacancy closed.');
    },
    onError: (failure) => {
      if (isConflict(failure)) onConflict();
      setMessage(failure instanceof ApiError ? failure.message : 'Changing vacancy status failed.');
    },
  });
  const busy = save.isPending || changeStatus.isPending;
  return (
    <form
      className="grid gap-4 p-6"
      aria-label="Vacancy description"
      onSubmit={(event) => {
        event.preventDefault();
        if (!busy) save.mutate();
      }}
    >
      <div className="grid gap-1">
        <label className="text-xs font-semibold text-[#6e7f71]" htmlFor="detail-title">Vacancy title</label>
        <input id="detail-title" className={inputClass} value={title} maxLength={200} disabled={busy} onChange={(event) => setTitle(event.target.value)} required />
      </div>
      <div className="grid gap-1">
        <label className="text-xs font-semibold text-[#6e7f71]" htmlFor="detail-description">Description</label>
        <textarea id="detail-description" className={inputClass} rows={5} value={description} maxLength={20000} disabled={busy} onChange={(event) => setDescription(event.target.value)} />
        <p className="text-xs text-[#68746a]">Apply any changes to ranking requirements on the Criteria tab.</p>
      </div>
      {message && <p role="status" className="text-sm text-[#345b43]">{message}</p>}
      <div className="flex flex-wrap gap-3">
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
          {vacancy.status === 'open' ? 'Close vacancy' : 'Reopen vacancy'}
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
  const [manual, setManual] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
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
    onSuccess: async () => {
      setConflict(false);
      setPopulatedProposals(null);
      setMessage('Criteria draft saved.');
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      await queryClient.invalidateQueries({ queryKey: ['vacancy', vacancyId] });
    },
    onError: (failure) => {
      if (isConflict(failure)) setConflict(true);
      setMessage(failure instanceof ApiError ? failure.message : 'Saving the criteria draft failed.');
    },
  });

  const approve = useMutation({
    mutationFn: ({ criteria, expectedRevision }: { criteria: Criterion[]; expectedRevision: number }) =>
      request<CriteriaRead>(`/vacancies/${vacancyId}/criteria/draft/approve`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ criteria, expected_revision: expectedRevision }),
      }),
    onSuccess: async () => {
      setConflict(false);
      setPopulatedProposals(null);
      setMessage('Criteria are active. Ranking updates automatically.');
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      await queryClient.invalidateQueries({ queryKey: ['vacancy', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
    },
    onError: (failure) => {
      if (isConflict(failure)) setConflict(true);
      setMessage(failure instanceof ApiError ? failure.message : 'Applying the criteria failed.');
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
      setMessage('Candidate attached to this vacancy.');
      void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['candidates'] });
    },
    onError: (failure) =>
      setMessage(failure instanceof ApiError ? failure.message : 'Attaching the candidate failed.'),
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
      setMessage('Candidate created and attached to this vacancy.');
      void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['candidates'] });
    },
    onError: (failure) =>
      setMessage(failure instanceof ApiError ? failure.message : 'Creating and attaching the candidate failed.'),
  });

  const data = vacancy.data;
  const draftCriteria = data?.latest_draft?.criteria ?? data?.active_criteria?.criteria ?? [];
  const candidateList = candidates.data ?? [];
  const activeCandidate = candidateList.some((candidate) => candidate.id === selectedCandidate)
    ? selectedCandidate
    : candidateList[0]?.id ?? '';
  const editorKey = data?.latest_draft ? `${data.latest_draft.id}:${data.latest_draft.revision}` : `initial:${data?.active_criteria?.id ?? 'none'}`;

  return (
    <main className="vacancy-workspace">
      <header className="masthead">
        <Link href="/" aria-label="TalentVector home" className="wordmark"><span className="brand-mark" aria-hidden="true">tv</span>TalentVector</Link>
        <nav className="flex flex-wrap items-center gap-5 text-sm text-[#4c6256]" aria-label="Workspace">
          <Link href="/vacancies">Vacancies</Link>
          <Link href="/settings">AI settings</Link>
        </nav>
      </header>
      <section className="intro">
        <h1>{data?.title ?? 'Vacancy'}</h1>
        {data && <p className="lede">{data.status === 'open' ? 'Open vacancy' : 'Closed vacancy'}</p>}
        {vacancy.isPending && <p role="status">Loading vacancy…</p>}
        {vacancy.isError && <p role="alert">This vacancy is unavailable.</p>}
      </section>
      {conflict && (
        <p role="alert" className="mb-4 rounded-md border border-[#e5c9b8] bg-[#fdf4ee] p-4 text-sm text-[#9e4b3e]">
          This vacancy changed. Reload the latest version before saving.
          <button type="button" className="ml-2 underline" onClick={() => location.reload()}>Reload</button>
        </p>
      )}
      {message && <p role="status" className="mb-4 text-sm text-[#345b43]">{message}</p>}
      {data && (
        <Tabs.Root value={tab} onValueChange={(value) => { if (typeof value === 'string') setTab(value); }}>
          <Tabs.List aria-label="Vacancy workspace" className="mb-5 flex flex-wrap gap-1 border-b border-[#dce3d9]">
            {['Overview', 'Criteria', 'Applicants', 'Shortlist'].map((name) => (
              <Tabs.Tab className="vacancy-tab" key={name} value={name.toLowerCase()}>{name}</Tabs.Tab>
            ))}
          </Tabs.List>

          <Tabs.Panel value="overview" className="grid gap-5">
            <section className="workspace-card grid gap-3 p-6" aria-labelledby="overview-progress">
              <h2 id="overview-progress">Applicant progress</h2>
              {overview.data && <RankingProgress ranking={overview.data} />}
              {overview.isPending && <p role="status">Loading progress…</p>}
              {overview.isError && <p role="alert">Applicant progress could not be loaded.</p>}
              <div className="flex flex-wrap gap-2">
                {data.status === 'open' && !data.active_criteria && <Button onClick={() => setTab('criteria')}>Set criteria to start ranking</Button>}
                <Button variant={data.active_criteria ? 'default' : 'outline'} onClick={() => setTab('applicants')}>
                  {data.active_criteria ? 'View applicants' : 'Open applicants'}
                </Button>
              </div>
            </section>
            <section className="workspace-card" aria-labelledby="description-title">
              <h2 id="description-title" className="px-6 pt-6">Job description</h2>
              <VacancyDescriptionForm key={JSON.stringify([data.id, data.title, data.description_revision])} vacancy={data} onConflict={() => setConflict(true)} />
            </section>
          </Tabs.Panel>

          <Tabs.Panel value="criteria" keepMounted>
            <div className="grid gap-5">
              <section className="workspace-card grid gap-5 p-6" aria-labelledby="criteria-draft-title">
                <h2 id="criteria-draft-title">Criteria draft</h2>
                <CriteriaSuggestions
                  vacancyId={vacancyId} description={data.description} descriptionRevision={data.description_revision}
                  disabled={data.status !== 'open'} unconfigured={!settings.data?.llm.ready} onCopyToEditor={setPopulatedProposals}
                />
                <CriteriaEditor
                  key={editorKey} initial={draftCriteria} expectedRevision={data.revision}
                  disabled={data.status !== 'open'} saving={saveDraft.isPending || approve.isPending} error={null}
                  onSave={async (criteria, expectedRevision) => { await saveDraft.mutateAsync({ criteria, expectedRevision }); }}
                  onApprove={async (criteria, expectedRevision) => { await approve.mutateAsync({ criteria, expectedRevision }); }}
                  descriptionRevision={data.description_revision} populatedProposals={populatedProposals}
                  onPopulatedProposalsConsumed={() => setPopulatedProposals(null)}
                />
              </section>

              <section className="workspace-card grid gap-3 p-6" aria-labelledby="active-criteria">
                <h2 id="active-criteria">Active criteria{data.active_criteria ? ` · Version ${data.active_criteria.ordinal}` : ''}</h2>
                {data.active_criteria ? (
                  <ul className="grid gap-2">
                    {data.active_criteria.criteria.map((criterion) => (
                      <li key={criterion.id} className="flex flex-wrap items-start justify-between gap-x-5 gap-y-1 border-t border-[#e9ede5] py-3 text-sm">
                        <div className="min-w-0">
                          <strong>{criterion.name}</strong>
                          <p className="text-[#4c6256]">{criterionSummary(criterion)}</p>
                        </div>
                        <span>{criterion.priority === 'mandatory' ? 'Required' : criterion.priority === 'preferred' ? 'Preferred' : 'Optional'} · {criterion.weight} points</span>
                      </li>
                    ))}
                  </ul>
                ) : <p>Apply a draft to start ranking CVs.</p>}
              </section>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="applicants" keepMounted>
            <div className="grid gap-5">
              <section className="workspace-card grid gap-4 p-6" aria-labelledby="upload-title">
                <h2 id="upload-title">Upload CVs</h2>
                {demo.data?.vacancy_id === vacancyId && (
                  <details className="text-sm">
                    <summary className="cursor-pointer font-medium">Synthetic demo CVs</summary>
                    <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
                      {demo.data.cv_filenames.map((filename) => (
                        <li key={filename}>
                          <a className="text-[#245346] underline" href={`/api/v1/demo/software-engineer/cvs/${encodeURIComponent(filename)}`} download>{filename}</a>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                <UploadPanel
                  vacancyId={vacancyId} disabled={data.status !== 'open'} llmReady={settings.data?.llm.ready === true}
                  onUploadSuccess={() => {
                    void queryClient.invalidateQueries({ queryKey: ['ranking', vacancyId] });
                    void queryClient.invalidateQueries({ queryKey: ['candidates'] });
                  }}
                />
              </section>
              <RankingWorkspace
                vacancyId={vacancyId} closed={data.status === 'closed'} enabled={tab === 'applicants'}
                onSetCriteria={() => setTab('criteria')}
              />
              <details className="workspace-card p-6" onToggle={(event) => setManual(event.currentTarget.open)}>
                <summary className="cursor-pointer font-medium">Add a candidate manually</summary>
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <div className="grid gap-1">
                  <label className="text-xs font-semibold text-[#6e7f71]" htmlFor="attach-candidate">Candidate</label>
                  <select id="attach-candidate" className={inputClass} value={activeCandidate} onChange={(event) => setSelectedCandidate(event.target.value)} disabled={candidateList.length === 0}>
                    {candidateList.map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.display_name}</option>)}
                  </select>
                  {candidates.isPending && <p role="status">Loading candidates…</p>}
                  {candidates.isError && <p role="alert">Candidate selection is unavailable.</p>}
                  <Button type="button" variant="outline" disabled={attach.isPending || activeCandidate === '' || data.status !== 'open'} onClick={() => attach.mutate(activeCandidate)}>Attach candidate</Button>
                </div>
                <form
                  className="grid gap-1"
                  aria-label="Create candidate"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (data.status === 'open' && newCandidate.trim() !== '' && !createAndAttach.isPending) createAndAttach.mutate();
                  }}
                >
                  <label className="text-xs font-semibold text-[#6e7f71]" htmlFor="new-candidate-name">New candidate name</label>
                  <input id="new-candidate-name" className={inputClass} value={newCandidate} maxLength={200} onChange={(event) => setNewCandidate(event.target.value)} />
                  <Button type="submit" disabled={createAndAttach.isPending || newCandidate.trim() === '' || data.status !== 'open'}>Create and attach</Button>
                </form>
              </div>

              </details>
            </div>
          </Tabs.Panel>

          <Tabs.Panel value="shortlist">
            <RankingWorkspace vacancyId={vacancyId} closed={data.status === 'closed'} shortlist />
          </Tabs.Panel>
        </Tabs.Root>
      )}
    </main>
  );
}
