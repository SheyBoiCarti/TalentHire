'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request, requestAll } from '@/lib/api';

type VacancyRead = components['schemas']['VacancyRead'];

function CreateFromUrl({ onOpen }: { onOpen: (open: boolean) => void }) {
  const create = useSearchParams().get('create');
  useEffect(() => {
    if (create === '1') onOpen(true);
  }, [create, onOpen]);
  return null;
}

export default function VacanciesPage() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [created, setCreated] = useState<VacancyRead | null>(null);
  const titleInput = useRef<HTMLInputElement>(null);
  const newRow = useRef<HTMLAnchorElement>(null);
  const focusedRow = useRef<string | null>(null);

  const vacancies = useQuery({
    queryKey: ['vacancies'],
    queryFn: ({ signal }) => requestAll<VacancyRead>('/vacancies', signal),
  });

  useEffect(() => {
    if (open) titleInput.current?.focus();
  }, [open]);

  useEffect(() => {
    if (!open && created && newRow.current && focusedRow.current !== created.id) {
      newRow.current.focus();
      focusedRow.current = created.id;
    }
  }, [created, open, vacancies.data]);

  const create = useMutation({
    mutationFn: () => request<VacancyRead>('/vacancies', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ title, description }),
    }),
    onSuccess: (vacancy) => {
      setTitle('');
      setDescription('');
      setCreated(vacancy);
      setOpen(false);
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
    },
  });

  return (
    <>
      <Suspense fallback={null}><CreateFromUrl onOpen={setOpen} /></Suspense>
      <header className="page-header">
        <h1>Vacancies</h1>
        <Button aria-controls="create-vacancy" aria-expanded={open} variant={open ? 'outline' : 'default'} onClick={() => setOpen(!open)}>
          {open ? 'Close new vacancy form' : 'New vacancy'}
        </Button>
      </header>

      <form
        id="create-vacancy"
        aria-label="New vacancy"
        className="workspace-card workspace-section mb-4 grid gap-3"
        hidden={!open}
        onSubmit={(event) => {
          event.preventDefault();
          if (title.trim() && !create.isPending) create.mutate();
        }}
      >
        <div className="grid gap-1">
          <label className="field-label" htmlFor="vacancy-title">Vacancy title</label>
          <input ref={titleInput} id="vacancy-title" className="field" value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} required />
        </div>
        <div className="grid gap-1">
          <label className="field-label" htmlFor="vacancy-description">Description (optional)</label>
          <textarea id="vacancy-description" className="field" rows={4} value={description} maxLength={20000} onChange={(event) => setDescription(event.target.value)} />
        </div>
        {create.isError && (
          <p role="alert" className="feedback feedback-error">
            {create.error instanceof ApiError ? create.error.message : 'Creating the vacancy failed.'}
          </p>
        )}
        <div><Button type="submit" disabled={create.isPending || !title.trim()}>{create.isPending ? 'Creating…' : 'Create vacancy'}</Button></div>
      </form>

      <p role="status" className={created ? 'feedback feedback-success mb-4' : 'sr-only'}>
        {created && `${created.title} created.`}
      </p>
      <section className="workspace-card">
        {vacancies.isError && (
          <div className="workspace-section action-row">
            <p role="alert" className="feedback feedback-error">Vacancies could not be loaded.</p>
            <Button variant="outline" disabled={vacancies.isFetching} onClick={() => vacancies.refetch()}>Retry vacancies</Button>
          </div>
        )}
        {vacancies.isPending && <p className="workspace-section" role="status">Loading vacancies…</p>}
        {vacancies.data && (
          <>
            <table aria-label="Vacancy list" role="table" className="workspace-table stacked-table vacancy-list">
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" scope="col">Vacancy</th>
                  <th role="columnheader" scope="col" className="w-24">Status</th>
                  <th role="columnheader" scope="col" className="w-[32%]">Criteria</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {vacancies.data.map((vacancy) => (
                  <tr role="row" key={vacancy.id}>
                    <td role="cell"><Link ref={created?.id === vacancy.id ? newRow : null} href={`/vacancies/${vacancy.id}`} className="text-link flex items-center font-medium max-md:min-h-11">{vacancy.title}</Link></td>
                    <td role="cell"><span className="cell-label" aria-hidden="true">Status </span>{vacancy.status === 'open' ? 'Open' : 'Closed'}</td>
                    <td role="cell">
                      <span className="cell-label" aria-hidden="true">Criteria </span>
                      {vacancy.active_criteria ? `Version ${vacancy.active_criteria.ordinal} active` : 'Criteria needed'}
                      {vacancy.latest_draft && <span className="metadata block">Draft pending</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {vacancies.data.length === 0 && <p className="workspace-section text-secondary">No vacancies yet. Select New vacancy to create one.</p>}
          </>
        )}
      </section>
      <p role="status" className="metadata mt-2">
        {vacancies.data && vacancies.isFetching && 'Updating vacancies…'}
      </p>
    </>
  );
}
