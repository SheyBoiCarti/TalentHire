'use client';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { CriteriaEditor } from '@/components/criteria-editor';
import { CriteriaSuggestions } from '@/components/criteria-suggestions';
import { UploadPanel } from '@/components/upload-panel';
import { ApplicantTable } from '@/components/applicant-table';
import { ApiError, request, requestAll } from '@/lib/api';
import { applicationsRefetchInterval } from '@/lib/polling';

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
        <p className="text-xs text-[#68746a]">Editing the description never changes approved criteria or approved evaluations.</p>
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
    case 'skill_context':
      return criterion.evaluation_config.skill;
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
      return `${criterion.evaluation_config.minimum_months} months · ${criterion.evaluation_config.skill}`;
  }
}

export default function VacancyWorkspacePage() {
  const params = useParams<{ id: string }>();
  const vacancyId = params.id;
  const queryClient = useQueryClient();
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
  });
  const applications = useQuery({
    queryKey: ['applications', vacancyId],
    queryFn: ({ signal }) => requestAll<ApplicationRead>(`/vacancies/${vacancyId}/applications`, signal),
    refetchInterval: (query) => applicationsRefetchInterval(query.state.data),
    refetchOnWindowFocus: true,
  });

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
      setMessage('Criteria approved and made immutable.');
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      await queryClient.invalidateQueries({ queryKey: ['vacancy', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['applications', vacancyId] });
    },
    onError: (failure) => {
      if (isConflict(failure)) setConflict(true);
      setMessage(failure instanceof ApiError ? failure.message : 'Approving the criteria failed.');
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
      void queryClient.invalidateQueries({ queryKey: ['applications', vacancyId] });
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
      void queryClient.invalidateQueries({ queryKey: ['applications', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['candidates'] });
    },
    onError: (failure) =>
      setMessage(failure instanceof ApiError ? failure.message : 'Creating and attaching the candidate failed.'),
  });

  const data = vacancy.data;
  const unconfigured = settings.data && (!settings.data.llm.ready || !settings.data.embedding.ready);
  const draftCriteria = data?.latest_draft?.criteria ?? data?.active_criteria?.criteria ?? [];
  const candidateList = candidates.data ?? [];
  const activeCandidate = candidateList.some((candidate) => candidate.id === selectedCandidate)
    ? selectedCandidate
    : candidateList[0]?.id ?? '';
  const editorKey = data?.latest_draft ? `${data.latest_draft.id}:${data.latest_draft.revision}` : `initial:${data?.active_criteria?.id ?? 'none'}`;

  return (
    <main>
      <header className="masthead">
        <Link href="/" aria-label="TalentVector home" className="wordmark"><span className="brand-mark" aria-hidden="true">tv</span>TalentVector</Link>
        <nav className="flex items-center gap-5 text-xs text-[#667267]" aria-label="Workspace">
          <Link href="/vacancies">Vacancies</Link>
          <Link href="/settings">AI settings</Link>
          <span className="local-label"><span /> Local workspace</span>
        </nav>
      </header>
      <section className="intro">
        <p className="eyebrow">VACANCY WORKSPACE</p>
        <h1>{data?.title ?? 'Vacancy'}</h1>
        <p className="lede">
          {data
            ? `${data.status === 'open' ? 'Open' : 'Closed'} · revision ${data.revision} · ${data.active_criteria ? `approved criteria v${data.active_criteria.ordinal}` : 'no approved criteria'}`
            : vacancy.isPending ? 'Loading the local vacancy record…' : null}
        </p>
      </section>
      {conflict && (
        <p role="alert" className="mb-6 rounded-md border border-[#e5c9b8] bg-[#fdf4ee] p-4 text-sm text-[#9e4b3e]">
          This vacancy changed elsewhere. Reload to see the current revision, then retry.
          <button type="button" className="ml-2 underline" onClick={() => location.reload()}>Reload</button>
        </p>
      )}
      {message && <p role="status" className="mb-6 text-sm text-[#345b43]">{message}</p>}
      {unconfigured && data?.status === 'open' && (
        <section className="workspace-card mb-6" aria-label="AI settings notice">
          <div className="p-6 text-sm text-[#68746a]">
            AI settings are not fully configured. Manual vacancy editing, criteria approval and candidate linking stay available.{' '}
            <Link href="/settings" className="text-[#245346] underline underline-offset-2">Set up AI settings</Link>.
          </div>
        </section>
      )}
      {vacancy.isError && (
        <section className="workspace-card mb-6">
          <p role="alert" className="p-6 text-sm text-[#9e4b3e]">This vacancy is unavailable. It may not exist or the local services are offline.</p>
        </section>
      )}
      {data && (
        <>
          <section className="workspace-card mb-8" aria-labelledby="vacancy-details">
            <div className="card-heading"><span className="section-index">01 / DESCRIPTION</span><span className="phase-label">Description revision {data.description_revision}</span></div>
            <VacancyDescriptionForm key={JSON.stringify([data.id, data.title, data.description_revision])} vacancy={data} onConflict={() => setConflict(true)} onSaved={(msg) => setMessage(msg)} />
          </section>

          <section className="workspace-card mb-8" aria-labelledby="criteria-title">
            <div className="card-heading"><span className="section-index">02 / CRITERIA</span><span className="phase-label">{data.latest_draft ? `Draft v${data.latest_draft.ordinal}` : 'New draft'}</span></div>
            <div className="grid gap-5 p-6">
              <h2 id="criteria-title" className="text-xl">Typed requirements</h2>
              <p className="text-sm text-[#68746a]">Weights are integers and active weights must total 100. Optional criteria always weigh zero. Nothing is normalized automatically.</p>
              <CriteriaSuggestions
                vacancyId={vacancyId}
                description={data.description}
                descriptionRevision={data.description_revision}
                disabled={data.status !== 'open'}
                unconfigured={!settings.data?.llm.ready}
                onCopyToEditor={(proposals) => {
                  setPopulatedProposals(proposals);
                }}
              />
              <CriteriaEditor
                key={editorKey}
                initial={draftCriteria}
                expectedRevision={data.revision}
                disabled={data.status !== 'open'}
                saving={saveDraft.isPending || approve.isPending}
                error={null}
                onSave={async (criteria, expectedRevision) => {
                  await saveDraft.mutateAsync({ criteria, expectedRevision });
                }}
                onApprove={async (criteria, expectedRevision) => {
                  await approve.mutateAsync({ criteria, expectedRevision });
                }}
                descriptionRevision={data.description_revision}
                populatedProposals={populatedProposals}
                onPopulatedProposalsConsumed={() => setPopulatedProposals(null)}
              />
            </div>
          </section>

          <section className="workspace-card mb-8" aria-labelledby="active-criteria">
            <div className="card-heading"><span className="section-index">03 / APPROVED SNAPSHOT</span><span className="phase-label">{data.active_criteria ? `v${data.active_criteria.ordinal} · immutable` : 'None yet'}</span></div>
            <div className="p-6">
              {data.active_criteria ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm" aria-label="Approved criteria">
                    <thead className="text-xs text-[#6e7f71]">
                      <tr><th className="pb-2">Name</th><th className="pb-2">Strategy</th><th className="pb-2">Scope</th><th className="pb-2">Priority</th><th className="pb-2">Weight</th></tr>
                    </thead>
                    <tbody>
                      {data.active_criteria.criteria.map((criterion) => (
                        <tr key={criterion.id} className="border-t border-[#e9ede5]">
                          <td className="py-2">{criterion.name}</td>
                          <td className="py-2">{criterion.evaluation_strategy.replaceAll('_', ' ')}</td>
                          <td className="py-2">{criterionSummary(criterion)}</td>
                          <td className="py-2">{criterion.priority}</td>
                          <td className="py-2">{criterion.weight}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-sm text-[#68746a]" id="active-criteria">No approved criteria version yet.</p>
              )}
            </div>
          </section>

          <section className="workspace-card mb-8" aria-labelledby="upload-title">
            <div className="card-heading"><span className="section-index">04 / CV INGESTION</span><span className="phase-label">Upload CVs</span></div>
            <div className="grid gap-5 p-6">
              <h2 id="upload-title" className="text-xl">Upload Candidate CVs</h2>
              <p className="text-sm text-[#68746a]">Upload PDF or DOCX CV documents. Candidates and extraction jobs are created atomically.</p>
              {demo.data?.vacancy_id === vacancyId && (
                <div className="rounded-md border border-[#dce2d9] p-4 text-sm">
                  <h3 className="font-semibold text-[#183930]">Synthetic demo CVs</h3>
                  <p className="mt-1 text-[#68746a]">Download the sample CVs and upload them below. Open each profile to verify its claims against the source.</p>
                  <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
                    {demo.data.cv_filenames.map((filename) => (
                      <li key={filename}>
                        <a className="text-[#245346] underline underline-offset-2" href={`/api/v1/demo/software-engineer/cvs/${encodeURIComponent(filename)}`} download>
                          {filename}
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <UploadPanel
                vacancyId={vacancyId}
                disabled={data.status !== 'open'}
                llmReady={settings.data?.llm.ready === true}
                onUploadSuccess={() => {
                  void queryClient.invalidateQueries({ queryKey: ['applications', vacancyId] });
                  void queryClient.invalidateQueries({ queryKey: ['candidates'] });
                }}
              />
            </div>
          </section>

          <section className="workspace-card mb-20" aria-labelledby="candidates-title">
            <div className="card-heading"><span className="section-index">05 / CANDIDATES</span><span className="phase-label">{applications.data && `${applications.data.length} attached`}</span></div>
            <div className="grid gap-5 p-6">
              <h2 id="candidates-title" className="text-xl">Explicit applications</h2>
              <p className="text-sm text-[#68746a]">Candidates are chosen by identity. Names are never matched or merged automatically.</p>
              <div className="grid gap-3 md:grid-cols-2">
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
              {applications.isPending && <p role="status">Loading attached candidates…</p>}
              {applications.isError && <p role="alert">Attached candidates are unavailable.</p>}
              {applications.data && applications.data.length > 0 && (
                <ul className="grid gap-2" aria-label="Attached candidates">
                  {applications.data.map((application) => (
                    <li key={application.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e9ede5] pt-2 text-sm">
                      <Link href={`/candidates/${application.candidate_id}?vacancy_id=${vacancyId}`} className="font-medium text-[#245346] underline underline-offset-2 hover:text-[#183930]">
                        {application.candidate_display_name}
                      </Link>
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                        <span className="text-xs text-[#68746a]">desired input revision {application.desired_input_revision} · {application.current_evaluation_id ? 'evaluated' : 'not evaluated'}</span>
                        <Link
                          href={`/candidates/${application.candidate_id}?vacancy_id=${vacancyId}#candidate-removal`}
                          className="text-xs font-semibold text-[#9e4b3e] underline underline-offset-2"
                          aria-label={`Remove candidate ${application.candidate_display_name}`}
                        >
                          Remove candidate
                        </Link>
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              {applications.data && (
                <div className="border-t border-[#e9ede5] pt-6">
                  <ApplicantTable
                    vacancy={data}
                    applications={applications.data}
                    activeEmbeddingGenerationId={
                      settings.isSuccess ? settings.data.active_generation_id : null
                    }
                  />
                </div>
              )}
            </div>
          </section>
        </>
      )}
      <footer><span>Built around evidence. Guided by people.</span><span>TalentVector / Local-first</span></footer>
    </main>
  );
}
