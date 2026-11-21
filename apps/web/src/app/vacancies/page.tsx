'use client';
import Link from 'next/link';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request, requestAll } from '@/lib/api';

type VacancyRead = components['schemas']['VacancyRead'];

const inputClass = 'w-full rounded-md border border-[#dce2d9] bg-white px-3 py-2 text-sm outline-none focus:border-[#53816e]';

export default function VacanciesPage() {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState<string | null>(null);

  const vacancies = useQuery({
    queryKey: ['vacancies'],
    queryFn: ({ signal }) => requestAll<VacancyRead>('/vacancies', signal),
  });

  const create = useMutation({
    mutationFn: () =>
      request<VacancyRead>('/vacancies', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ title, description }),
      }),
    onSuccess: () => {
      setTitle('');
      setDescription('');
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
    },
    onError: (failure) =>
      setError(failure instanceof ApiError ? failure.message : 'Creating the vacancy failed.'),
  });

  return (
    <main>
      <header className="masthead">
        <Link href="/" aria-label="TalentVector home" className="wordmark"><span className="brand-mark" aria-hidden="true">tv</span>TalentVector</Link>
        <nav className="flex items-center gap-5 text-xs text-[#667267]" aria-label="Workspace">
          <Link href="/settings">AI settings</Link>
          <span className="local-label"><span /> Local workspace</span>
        </nav>
      </header>
      <section className="intro">
        <p className="eyebrow">VACANCIES</p>
        <h1>Requirements you can inspect</h1>
        <p className="lede">Create a vacancy, type the criteria yourself and approve an immutable version. No AI provider is needed for this manual workflow.</p>
      </section>
      <section className="workspace-card mb-8" aria-labelledby="create-vacancy">
        <div className="card-heading"><span className="section-index">01 / NEW VACANCY</span><span className="phase-label">Manual</span></div>
        <form
          className="grid gap-4 p-6"
          onSubmit={(event) => {
            event.preventDefault();
            if (title.trim() !== '' && !create.isPending) create.mutate();
          }}
        >
          <div className="grid gap-1">
            <label className="text-xs font-semibold text-[#6e7f71]" htmlFor="vacancy-title">Vacancy title</label>
            <input id="vacancy-title" className={inputClass} value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} required />
          </div>
          <div className="grid gap-1">
            <label className="text-xs font-semibold text-[#6e7f71]" htmlFor="vacancy-description">Description (optional)</label>
            <textarea id="vacancy-description" className={inputClass} rows={4} value={description} maxLength={20000} onChange={(event) => setDescription(event.target.value)} />
          </div>
          {error && <p role="alert" className="text-sm text-[#9e4b3e]">{error}</p>}
          <div>
            <Button type="submit" disabled={create.isPending || title.trim() === ''}>{create.isPending ? 'Creating…' : 'Create vacancy'}</Button>
          </div>
        </form>
      </section>
      <section className="workspace-card mb-20" aria-labelledby="vacancy-list">
        <div className="card-heading"><span className="section-index">02 / OPEN WORK</span><span className="phase-label">{vacancies.data && `${vacancies.data.length} total`}</span></div>
        <div className="p-6">
          {vacancies.isError && (
            <p role="alert" className="text-sm text-[#9e4b3e]">Vacancies are unavailable. Check the local services and retry.</p>
          )}
          {vacancies.isPending && <p role="status">Loading vacancies…</p>}
          {vacancies.data?.length === 0 && (
            <p className="text-sm text-[#68746a]" id="vacancy-list">No vacancies yet. Create the first one above.</p>
          )}
          {vacancies.data && vacancies.data.length > 0 && (
            <ul className="grid gap-3" aria-label="Vacancy list">
              {vacancies.data.map((vacancy) => (
                <li key={vacancy.id} className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e9ede5] pb-3 last:border-b-0 last:pb-0">
                  <div>
                    <Link href={`/vacancies/${vacancy.id}`} className="text-sm font-semibold text-[#245346] underline-offset-2 hover:underline">{vacancy.title}</Link>
                    <p className="mt-1 text-xs text-[#68746a]">
                      {vacancy.status === 'open' ? 'Open' : 'Closed'} · revision {vacancy.revision} ·{' '}
                      {vacancy.active_criteria ? `approved criteria v${vacancy.active_criteria.ordinal}` : 'no approved criteria'}
                      {vacancy.latest_draft ? ` · draft v${vacancy.latest_draft.ordinal} pending` : ''}
                    </p>
                  </div>
                  <Link href={`/vacancies/${vacancy.id}`} className="text-xs text-[#245346] underline-offset-2 hover:underline">Open workspace</Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
      <footer><span>Built around evidence. Guided by people.</span><span>TalentVector / Local-first</span></footer>
    </main>
  );
}
