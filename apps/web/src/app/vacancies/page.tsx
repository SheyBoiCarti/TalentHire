'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Dialog } from '@base-ui/react/dialog';
import { Briefcase, Info, Plus, Search, Trash2, X } from 'lucide-react';
import type { components } from '@api-types';
import { DeleteVacancyDialog } from '@/components/delete-vacancy-dialog';
import { Button } from '@/components/ui/button';
import { WorkspaceDialog } from '@/components/workspace-dialog';
import { WorkspacePage } from '@/components/workspace-page';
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

  const counts = useMemo(() => {
    let openCount = 0;
    let closedCount = 0;
    for (const vacancy of allVacancies) {
      if (vacancy.status === 'open') openCount += 1;
      else closedCount += 1;
    }
    return { all: allVacancies.length, open: openCount, closed: closedCount };
  }, [allVacancies]);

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
          <p className="mt-1 text-[13px] text-secondary">Create roles and manage their evaluation workflows.</p>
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
          placement="end"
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
            <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5">
              <div className="grid gap-1.5">
                <label className="field-label" htmlFor="vacancy-title">Vacancy title</label>
                <input
                  ref={titleInput}
                  id="vacancy-title"
                  className="field"
                  value={title}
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
                  className="field min-h-[160px]"
                  rows={6}
                  value={description}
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

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border bg-muted/40 px-5 py-3">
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

      <section className="workspace-card">
        {vacancies.data && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
            <div role="group" aria-label="Vacancy status filter" className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { id: 'all', label: 'All', count: counts.all },
                  { id: 'open', label: 'Open', count: counts.open },
                  { id: 'closed', label: 'Closed', count: counts.closed },
                ] as const
              ).map((item) => {
                const active = statusFilter === item.id;
                return (
                  <Button
                    key={item.id}
                    type="button"
                    size="sm"
                    variant={active ? 'secondary' : 'ghost'}
                    aria-pressed={active}
                    onClick={() => setStatusFilter(item.id)}
                  >
                    <span>{item.label}</span>
                    <span className="tabular-nums text-xs text-secondary">{item.count}</span>
                  </Button>
                );
              })}
            </div>

            <div className="relative w-full max-w-[280px] min-w-0">
              <Search
                className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-icon"
                strokeWidth={1.65}
                aria-hidden="true"
              />
              <input
                type="search"
                aria-label="Search vacancies"
                placeholder="Search vacancies"
                value={search}
                maxLength={200}
                onChange={(event) => setSearch(event.target.value)}
                className="field field-with-icon"
              />
            </div>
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
          <>
            <table aria-label="Vacancy list" role="table" className="workspace-table stacked-table vacancy-list">
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" scope="col">Vacancy</th>
                  <th role="columnheader" scope="col" className="w-28">Status</th>
                  <th role="columnheader" scope="col" className="w-[34%]">Criteria</th>
                  <th role="columnheader" scope="col" className="w-28">Actions</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {filteredVacancies.map((vacancy) => (
                  <tr role="row" key={vacancy.id}>
                    <td role="cell">
                      <Link
                        ref={created?.id === vacancy.id ? newRow : null}
                        href={`/vacancies/${vacancy.id}`}
                        className="text-link inline-flex items-center font-medium max-md:min-h-11"
                      >
                        {vacancy.title}
                      </Link>
                    </td>
                    <td role="cell">
                      <span className="cell-label" aria-hidden="true">Status </span>
                      <span className={vacancy.status === 'open' ? 'text-foreground' : 'text-secondary'}>
                        {vacancy.status === 'open' ? 'Open' : 'Closed'}
                      </span>
                    </td>
                    <td role="cell">
                      <span className="cell-label" aria-hidden="true">Criteria </span>
                      <span>
                        {vacancy.active_criteria ? `Version ${vacancy.active_criteria.ordinal} active` : 'Criteria needed'}
                      </span>
                      {vacancy.latest_draft && <span className="metadata block">Draft pending</span>}
                    </td>
                    <td role="cell">
                      <Button
                        type="button"
                        variant="destructive"
                        size="xs"
                        aria-label={`Delete ${vacancy.title}`}
                        onClick={() => setDeleting({ id: vacancy.id, title: vacancy.title })}
                      >
                        <Trash2 className="size-3.5" strokeWidth={1.65} aria-hidden="true" />
                        Delete
                      </Button>
                    </td>
                  </tr>
                ))}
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
          </>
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
