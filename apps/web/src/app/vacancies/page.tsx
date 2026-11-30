'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Dialog } from '@base-ui/react/dialog';
import { Briefcase, ChevronRight, Info, Plus, Search, Trash2, X } from 'lucide-react';
import type { components } from '@api-types';
import { DeleteVacancyDialog } from '@/components/delete-vacancy-dialog';
import { Button } from '@/components/ui/button';
import { WorkspaceDialog } from '@/components/workspace-dialog';
import { WorkspacePage } from '@/components/workspace-page';
import { WorkspaceSearch, WorkspaceStatus } from '@/components/workspace-ui';
import { loadVacancyApplicantCounts } from '@/lib/dashboard';
import { vacancyHref } from '@/lib/vacancy-location';
import { ApiError, request, requestAll } from '@/lib/api';

type VacancyRead = components['schemas']['VacancyRead'];
type StatusFilter = 'all' | 'open' | 'closed';

function CreateFromUrl({ onOpen }: { onOpen: () => void }) {
  const create = useSearchParams().get('create');
  const handled = useRef(false);

  useEffect(() => {
    if (create === '1') {
      if (!handled.current) {
        handled.current = true;
        onOpen();
      }
    } else {
      handled.current = false;
    }
  }, [create, onOpen]);

  return null;
}

function DeletedFromUrl({ onDeleted }: { onDeleted: (title: string) => void }) {
  const deleted = useSearchParams().get('deleted');
  const handled = useRef<string | null>(null);

  useEffect(() => {
    if (deleted && handled.current !== deleted) {
      handled.current = deleted;
      onDeleted(deleted);
    } else if (!deleted) {
      handled.current = null;
    }
  }, [deleted, onDeleted]);

  return null;
}

export default function VacanciesPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [created, setCreated] = useState<VacancyRead | null>(null);
  const [deletedTitle, setDeletedTitle] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<{ id: string; title: string } | null>(null);

  const titleInput = useRef<HTMLInputElement>(null);
  const newVacancyButton = useRef<HTMLButtonElement>(null);
  const newRow = useRef<HTMLAnchorElement>(null);
  const focusedRow = useRef<string | null>(null);
  const createdDuringClose = useRef(false);

  const vacancies = useQuery({
    queryKey: ['vacancies'],
    queryFn: ({ signal }) => requestAll<VacancyRead>('/vacancies', signal),
  });

  function openDrawer() {
    createdDuringClose.current = false;
    setOpen(true);
  }

  function clearCreateParam() {
    if (typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('create') === '1') {
      router.replace('/vacancies');
    }
  }

  function handleDialogClose() {
    setOpen(false);
    clearCreateParam();
    if (createdDuringClose.current) {
      createdDuringClose.current = false;
      return;
    }
    requestAnimationFrame(() => newVacancyButton.current?.focus());
  }

  useEffect(() => {
    if (!open && created && newRow.current && focusedRow.current !== created.id) {
      newRow.current.focus();
      focusedRow.current = created.id;
    }
  }, [created, open, vacancies.data, search, statusFilter]);

  const create = useMutation({
    mutationFn: () => request<VacancyRead>('/vacancies', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ title, description }),
    }),
    onSuccess: (vacancy) => {
      createdDuringClose.current = true;
      setTitle('');
      setDescription('');
      setDeletedTitle(null);
      setCreated(vacancy);
      focusedRow.current = null;
      if (search.trim() && !vacancy.title.toLowerCase().includes(search.trim().toLowerCase())) {
        setSearch('');
      }
      if (statusFilter === 'closed') {
        setStatusFilter('all');
      }
      setOpen(false);
      clearCreateParam();
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
    },
  });

  const allVacancies = useMemo(() => vacancies.data ?? [], [vacancies.data]);
  const normalizedSearch = search.trim().toLowerCase();
  const filteredVacancies = useMemo(() => {
    return allVacancies.filter((vacancy) => {
      if (statusFilter !== 'all' && vacancy.status !== statusFilter) return false;
      if (normalizedSearch && !vacancy.title.toLowerCase().includes(normalizedSearch)) return false;
      return true;
    });
  }, [allVacancies, normalizedSearch, statusFilter]);

  const visibleIds = useMemo(() => filteredVacancies.map(({ id }) => id), [filteredVacancies]);
  const applicantCounts = useQuery({
    queryKey: ['vacancy-applicant-counts', visibleIds],
    queryFn: ({ signal }) => loadVacancyApplicantCounts(visibleIds, signal),
    enabled: vacancies.isSuccess,
    refetchOnWindowFocus: true,
  });

  return (
    <WorkspacePage section="Vacancies">
      <Suspense fallback={null}>
        <CreateFromUrl onOpen={openDrawer} />
        <DeletedFromUrl
          onDeleted={(deletedName) => {
            setCreated(null);
            setDeletedTitle(deletedName);
            router.replace('/vacancies');
          }}
        />
      </Suspense>

      <header className="page-header">
        <div>
          <h1>Vacancies</h1>
          <p className="mt-1 text-[13px] text-secondary">Manage roles and their applicant evaluation workflows.</p>
        </div>
        <Button
          ref={newVacancyButton}
          type="button"
          aria-expanded={open}
          onClick={openDrawer}
        >
          <Plus className="size-4" strokeWidth={1.65} aria-hidden="true" />
          New vacancy
        </Button>
      </header>

      {open && (
        <WorkspaceDialog
          label="New vacancy"
          initialFocus={titleInput}
          dismissible={!create.isPending}
          onClose={handleDialogClose}
        >
          <div className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
            <div className="min-w-0">
              <Dialog.Title className="text-[18px] leading-6 font-semibold text-foreground">New vacancy</Dialog.Title>
              <Dialog.Description className="mt-1 text-xs text-secondary">
                Start a new recruitment workflow.
              </Dialog.Description>
            </div>
            <Dialog.Close
              render={
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Close new vacancy drawer"
                  title="Close new vacancy drawer"
                  disabled={create.isPending}
                />
              }
            >
              <X className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
            </Dialog.Close>
          </div>

          <form
            id="create-vacancy"
            aria-label="New vacancy"
            className="flex min-h-0 flex-1 flex-col"
            onSubmit={(event) => {
              event.preventDefault();
              if (title.trim() && !create.isPending) create.mutate();
            }}
          >
            <div className="flex-1 space-y-4 px-[22px] py-[22px]">
              <div className="grid gap-1.5">
                <label className="field-label" htmlFor="vacancy-title">Vacancy title</label>
                <input
                  ref={titleInput}
                  id="vacancy-title"
                  className="field"
                  value={title}
                  placeholder="e.g. Software Engineer"
                  maxLength={200}
                  disabled={create.isPending}
                  onChange={(event) => setTitle(event.target.value)}
                  required
                />
              </div>

              <div className="grid gap-1.5">
                <label className="field-label" htmlFor="vacancy-description">Description (optional)</label>
                <textarea
                  id="vacancy-description"
                  className="field min-h-[90px]"
                  rows={3}
                  value={description}
                  placeholder="Describe the role and requirements"
                  maxLength={20000}
                  disabled={create.isPending}
                  onChange={(event) => setDescription(event.target.value)}
                />
                <p className="metadata">You can generate evaluation criteria from this description later.</p>
              </div>

              <div className="flex items-start gap-2.5 border-l-2 border-control bg-muted p-3 text-xs text-secondary">
                <Info className="mt-0.5 size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                <p>Next, configure the evaluation criteria and upload applicant CVs.</p>
              </div>

              {create.isError && (
                <p role="alert" className="feedback feedback-error">
                  {create.error instanceof ApiError ? create.error.message : 'Creating the vacancy failed.'}
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border px-[22px] py-[15px]">
              <Dialog.Close
                render={
                  <Button
                    type="button"
                    variant="outline"
                    disabled={create.isPending}
                  />
                }
              >
                Cancel
              </Dialog.Close>
              <Button type="submit" disabled={create.isPending || !title.trim()}>
                <Plus className="size-4" strokeWidth={1.65} aria-hidden="true" />
                {create.isPending ? 'Creating…' : 'Create vacancy'}
              </Button>
            </div>
          </form>
        </WorkspaceDialog>
      )}

      <p role="status" className={created || deletedTitle ? 'feedback feedback-success mb-4' : 'sr-only'}>
        {created ? `${created.title} created.` : deletedTitle ? `${deletedTitle} deleted.` : ''}
      </p>

      <section aria-label="Vacancy directory">
        {vacancies.data && (
          <div className="workspace-toolbar">
            <div role="group" aria-label="Vacancy status filter" className="workspace-segment">
              {([{ id: 'all', label: 'All' }, { id: 'open', label: 'Open' }, { id: 'closed', label: 'Closed' }] as const).map(({ id, label }) => (
                <Button key={id} type="button" variant="ghost" aria-pressed={statusFilter === id} onClick={() => setStatusFilter(id)}>
                  {label}
                </Button>
              ))}
            </div>
            <WorkspaceSearch label="Search vacancies" value={search} maxLength={200} onChange={(event) => setSearch(event.target.value)} />
          </div>
        )}

        {vacancies.isError && (
          <div className="workspace-section action-row">
            <p role="alert" className="feedback feedback-error">Vacancies could not be loaded.</p>
            <Button variant="outline" disabled={vacancies.isFetching} onClick={() => vacancies.refetch()}>
              Retry vacancies
            </Button>
          </div>
        )}

        {vacancies.isPending && <p className="workspace-section" role="status">Loading vacancies…</p>}

        {vacancies.data && (
          <div className="workspace-table-wrap">
            <table aria-label="Vacancy list" role="table" className="workspace-table stacked-table vacancy-list">
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" scope="col">Vacancy</th>
                  <th role="columnheader" scope="col" className="w-[16%]">Status</th>
                  <th role="columnheader" scope="col" className="w-[17%]">Applicants</th>
                  <th role="columnheader" scope="col" className="w-[25%]">Evaluation criteria</th>
                  <th role="columnheader" scope="col" className="w-[94px]"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {filteredVacancies.map((vacancy) => {
                  const overviewUrl = vacancyHref(vacancy.id, { tab: 'overview' });
                  return (
                  <tr
                    role="row"
                    key={vacancy.id}
                    className="cursor-pointer"
                    onClick={(event) => {
                      const target = event.target as HTMLElement;
                      if (target.closest('a, button, input, select, textarea')) return;
                      router.push(overviewUrl);
                    }}
                  >
                    <td role="cell">
                      <Link
                        ref={created?.id === vacancy.id ? newRow : null}
                        href={overviewUrl}
                        className="inline-flex items-center font-semibold hover:text-primary max-md:min-h-11"
                      >
                        {vacancy.title}
                      </Link>
                    </td>
                    <td role="cell">
                      <span className="cell-label" aria-hidden="true">Status </span>
                      <WorkspaceStatus tone={vacancy.status === 'open' ? 'good' : undefined}>
                        {vacancy.status === 'open' ? 'Open' : 'Closed'}
                      </WorkspaceStatus>
                    </td>
                    <td role="cell" className="tabular-nums">
                      <span className="cell-label" aria-hidden="true">Applicants </span>
                      {applicantCounts.data?.[vacancy.id] ?? (applicantCounts.isPending ? '…' : '—')}
                    </td>
                    <td role="cell">
                      <span className="cell-label" aria-hidden="true">Evaluation criteria </span>
                      <WorkspaceStatus tone={vacancy.active_criteria ? 'good' : 'warning'}>
                        {vacancy.active_criteria ? `Version ${vacancy.active_criteria.ordinal} active` : 'Criteria needed'}
                      </WorkspaceStatus>
                      {vacancy.latest_draft && <span className="metadata block">Draft pending</span>}
                    </td>
                    <td role="cell">
                      <div className="flex items-center justify-end gap-1 max-md:justify-start">
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          className="text-danger"
                          aria-label={`Delete ${vacancy.title}`}
                          title={`Delete ${vacancy.title}`}
                          onClick={() => setDeleting({ id: vacancy.id, title: vacancy.title })}
                        >
                          <Trash2 className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                        </Button>
                        <Link href={overviewUrl} className="row-action justify-center" aria-label={`View overview for ${vacancy.title}`}>
                          <ChevronRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
                        </Link>
                      </div>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>

            {allVacancies.length === 0 && (
              <div className="flex flex-col items-center gap-2 px-4 py-10 text-center">
                <Briefcase className="size-6 text-icon" strokeWidth={1.65} aria-hidden="true" />
                <h3>No vacancies yet</h3>
                <p className="max-w-md text-[13px] text-secondary">
                  Select New vacancy to create a role and start evaluating candidates.
                </p>
              </div>
            )}

            {allVacancies.length > 0 && filteredVacancies.length === 0 && (
              <div className="flex flex-col items-center gap-2 px-4 py-10 text-center">
                <Search className="size-6 text-icon" strokeWidth={1.65} aria-hidden="true" />
                <h3>No matching vacancies</h3>
                <p className="max-w-md text-[13px] text-secondary">
                  Try clearing the search or switching the status filter.
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSearch('');
                    setStatusFilter('all');
                  }}
                >
                  Clear filters
                </Button>
              </div>
            )}
          </div>
        )}
      </section>

      <p role="status" className="metadata mt-2">
        {vacancies.data && vacancies.isFetching && 'Updating vacancies…'}
      </p>

      {deleting && (
        <DeleteVacancyDialog
          vacancy={deleting}
          onClose={() => setDeleting(null)}
          onDeleted={(deleted) => {
            setDeleting(null);
            if (created?.id === deleted.id) setCreated(null);
            setDeletedTitle(deleted.title);
            requestAnimationFrame(() => newVacancyButton.current?.focus());
          }}
        />
      )}
    </WorkspacePage>
  );
}
