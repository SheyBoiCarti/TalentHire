'use client';

import { Suspense, useEffect } from 'react';
import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Briefcase, Download, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { ProfileReview } from '@/components/profile-review';
import { WorkspacePage } from '@/components/workspace-page';
import { ApiError, request } from '@/lib/api';

type CandidateRead = components['schemas']['CandidateRead'];
type ProfileRead = components['schemas']['ProfileRead'];
type JobRead = components['schemas']['JobRead'];
type CandidateLinks = components['schemas']['CandidateLinks'];
type VacancyRead = components['schemas']['VacancyRead'];

function CandidateDetailContent() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const vacancyId = searchParams?.get('vacancy_id');
  const candidateId = params.id;
  const queryClient = useQueryClient();
  const router = useRouter();

  const candidateQuery = useQuery({
    queryKey: ['candidate', candidateId],
    queryFn: () => request<CandidateRead>(`/candidates/${candidateId}`),
    retry: 1,
  });

  const profileQuery = useQuery({
    queryKey: ['profile', candidateId],
    queryFn: async () => {
      try {
        return await request<ProfileRead>(`/profiles/${candidateId}`);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          return null;
        }
        throw err;
      }
    },
    retry: 1,
  });

  const candidate = candidateQuery.data;
  const profile = profileQuery.data ?? null;
  const links = useQuery({
    queryKey: ['candidate-links', candidateId],
    queryFn: () => request<CandidateLinks>(`/candidates/${candidateId}/links`),
    enabled: candidate?.status === 'active',
  });
  const vacancyQuery = useQuery({
    queryKey: ['vacancy', vacancyId],
    queryFn: () => request<VacancyRead>(`/vacancies/${vacancyId}`),
    enabled: Boolean(vacancyId),
  });

  const deletion = useMutation({
    mutationFn: () => request<JobRead>(`/candidates/${candidateId}`, { method: 'DELETE' }),
    onSuccess: (job) => queryClient.setQueryData(['candidate-deletion', job.id], job),
  });
  const deletionJobId = deletion.data?.id;
  const deletionJob = useQuery({
    queryKey: ['candidate-deletion', deletionJobId],
    queryFn: () => request<JobRead>(`/jobs/${deletionJobId}`),
    enabled: Boolean(deletionJobId) && !deletion.isPending,
    initialData: deletion.data,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'queued' || status === 'running' ? 1500 : false;
    },
  });
  const deletionStatus = deletionJob.data?.status;
  const deleting = deletion.isPending || deletionStatus === 'queued' || deletionStatus === 'running';
  const deletionFailed = deletionStatus === 'failed' || deletionStatus === 'cancelled';

  useEffect(() => {
    if (deletionStatus !== 'succeeded') return;

    void queryClient.invalidateQueries({ queryKey: ['candidates'] });
    void queryClient.invalidateQueries({ queryKey: ['applications'] });
    void queryClient.invalidateQueries({ queryKey: ['ranking'] });
    void queryClient.invalidateQueries({ queryKey: ['upload-history'] });
    router.replace(vacancyId ? `/vacancies/${vacancyId}` : '/vacancies');
  }, [deletionStatus, queryClient, router, vacancyId]);

  function removeCandidate() {
    if (window.confirm('Permanently delete this candidate, including their CVs, profile, and all applications?')) {
      deletion.mutate();
    }
  }

  const missing = candidateQuery.error instanceof ApiError && candidateQuery.error.status === 404;
  const canReview = candidate?.status === 'active' && !deleting && !deletionFailed && deletionStatus !== 'succeeded';
  const linkedVacancyTitle = links.data?.vacancies.find((vacancy) => vacancy.id === vacancyId)?.title;
  const vacancyTitle = vacancyQuery.data?.title ?? linkedVacancyTitle ?? 'Vacancy';

  const breadcrumbs = vacancyId
    ? [{ label: 'Vacancies', href: '/vacancies' }, { label: vacancyTitle, href: `/vacancies/${vacancyId}` }, { label: candidate?.display_name ?? 'Candidate' }]
    : [{ label: 'Vacancies', href: '/vacancies' }, { label: candidate?.display_name ?? 'Candidate' }];

  return (
    <WorkspacePage breadcrumbs={breadcrumbs}>
      <header className="page-header">
        <h1 data-testid="candidate-display-name" className="min-w-0 [overflow-wrap:anywhere]">{candidate?.display_name ?? 'Candidate'}</h1>
      </header>
      {!candidate && candidateQuery.isPending && <p role="status" className="feedback">Loading candidate record…</p>}
      {candidateQuery.isError && deletionStatus !== 'succeeded' && (
        <div className="action-row mb-4">
          <p role="alert" className="feedback feedback-error">
            {missing ? 'This candidate is unavailable.' : 'The candidate could not be loaded.'}
          </p>
          {!missing && <Button variant="outline" disabled={candidateQuery.isFetching} onClick={() => candidateQuery.refetch()}>Retry candidate</Button>}
        </div>
      )}

      {candidate && canReview && (
        <div className="workspace-split">
          <section className="workspace-card workspace-section grid gap-3" aria-labelledby="profile-review-title">
            <h2 id="profile-review-title">Profile review</h2>
            {profileQuery.isError && (
              <div className="action-row">
                <p role="alert" className="feedback feedback-error">Could not load the candidate profile.</p>
                <Button variant="outline" disabled={profileQuery.isFetching} onClick={() => profileQuery.refetch()}>Retry loading profile</Button>
              </div>
            )}
            {profileQuery.isPending && <p role="status">Loading profile…</p>}
            {profileQuery.data !== undefined && (
              <ProfileReview
                candidate={candidate}
                initialProfile={profile}
                onProfileUpdated={(updated) => {
                  queryClient.setQueryData(['profile', candidateId], updated);
                  void queryClient.invalidateQueries({ queryKey: ['candidate', candidateId] });
                }}
              />
            )}
          </section>

          <div className="grid gap-4">
            {links.isError && (
              <div className="action-row">
                <p role="alert" className="feedback feedback-error">CVs and vacancy links could not be loaded.</p>
                <Button variant="outline" disabled={links.isFetching} onClick={() => links.refetch()}>Retry links</Button>
              </div>
            )}
            <section className="workspace-card workspace-section grid gap-2" aria-labelledby="original-cvs-title">
              <h2 id="original-cvs-title">Original CVs</h2>
              {links.isPending && <p role="status" className="text-secondary">Loading original CVs…</p>}
              {links.isError && <p className="text-secondary">Original CVs could not be loaded.</p>}
              {links.data?.documents.length === 0 && <p className="text-secondary">No CV uploaded.</p>}
              {!!links.data?.documents.length && (
                <ul className="divide-y divide-border">
                  {links.data.documents.map((document) => (
                    <li key={document.id} className="py-1">
                      <a className="row-action text-link inline-flex items-center gap-1.5" href={`/api/v1/documents/${document.id}/content`} download>
                        <Download className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                        <span>{document.filename}</span>
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="workspace-card workspace-section grid gap-2" aria-labelledby="candidate-vacancies-title">
              <h2 id="candidate-vacancies-title">Vacancies</h2>
              {links.isPending && <p role="status" className="text-secondary">Loading linked vacancies…</p>}
              {links.isError && <p className="text-secondary">Linked vacancies could not be loaded.</p>}
              {links.data?.vacancies.length === 0 && <p className="text-secondary">No linked vacancies.</p>}
              {!!links.data?.vacancies.length && (
                <ul className="divide-y divide-border">
                  {links.data.vacancies.map((vacancy) => (
                    <li key={vacancy.id} className="py-1">
                      <Link className="row-action text-link inline-flex items-center gap-1.5" href={`/vacancies/${vacancy.id}`}>
                        <Briefcase className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                        <span>{vacancy.title}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>
      )}

      {candidate && deletionStatus !== 'succeeded' && (
        <section className="workspace-card workspace-section mt-4 grid justify-items-start gap-2" aria-labelledby="candidate-removal-title">
          <h2 id="candidate-removal-title">Candidate removal</h2>
          <Button type="button" variant="destructive" disabled={deleting} onClick={removeCandidate}>
            <Trash2 className="size-4" strokeWidth={1.65} aria-hidden="true" />
            {deleting ? 'Removing candidate…' : deletionFailed || candidate.status === 'deleting'
              ? 'Resume candidate removal'
              : 'Permanently delete candidate'}
          </Button>
          {deleting && <p role="status" className="metadata">Candidate removal is in progress.</p>}
          {(deletion.error || deletionFailed) && (
            <p role="alert" className="feedback feedback-error">
              {deletion.error instanceof ApiError
                ? deletion.error.message
                : `Candidate removal could not finish${deletionJob.data?.safe_error ? ` (${deletionJob.data.safe_error})` : ''}.`}
            </p>
          )}
          {deletionJob.isError && (
            <div className="action-row">
              <p role="alert" className="feedback feedback-error">Candidate removal status could not be loaded.</p>
              <Button variant="outline" disabled={deletionJob.isFetching} onClick={() => deletionJob.refetch()}>Retry status</Button>
            </div>
          )}
        </section>
      )}
    </WorkspacePage>
  );
}

export default function CandidateDetailPage() {
  return (
    <Suspense
      fallback={
        <WorkspacePage breadcrumbs={[{ label: 'Vacancies', href: '/vacancies' }, { label: 'Candidate' }]}>
          <p role="status" className="feedback">Loading candidate record…</p>
        </WorkspacePage>
      }
    >
      <CandidateDetailContent />
    </Suspense>
  );
}
