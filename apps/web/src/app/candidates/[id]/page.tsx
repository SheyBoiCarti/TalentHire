'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { Dialog } from '@base-ui/react/dialog';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { ArrowLeft, ArrowRight, Briefcase, Download, Trash2 } from 'lucide-react';
import { Button, buttonVariants } from '@/components/ui/button';
import { ProfileReview } from '@/components/profile-review';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';
import { WorkspacePage } from '@/components/workspace-page';
import { ApiError, request } from '@/lib/api';
import { readVacancyLocation, vacancyHref } from '@/lib/vacancy-location';

type CandidateRead = components['schemas']['CandidateRead'];
type ProfileRead = components['schemas']['ProfileRead'];
type JobRead = components['schemas']['JobRead'];
type CandidateLinks = components['schemas']['CandidateLinks'];
type VacancyRead = components['schemas']['VacancyRead'];
type RankingPage = components['schemas']['RankingPage'];
type RankedApplicant = components['schemas']['RankedApplicant'];

const LINKED_STATUS_LABELS: Record<RankedApplicant['state'], string> = {
  ranked: 'Ready for review',
  insufficient: 'Insufficient CV evidence',
  processing: 'Processing CV',
  needs_file: 'Needs a readable file',
  extraction_failed: 'Extraction failed',
  awaiting_criteria: 'Awaiting criteria',
  no_cv: 'No CV uploaded',
};

function linkedStatusText(applicant: RankedApplicant | undefined): string | null {
  if (!applicant) return null;
  if (applicant.shortlisted) return 'Shortlisted';
  return LINKED_STATUS_LABELS[applicant.state];
}

function CandidateDetailContent() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const vacancyId = searchParams?.get('vacancy_id');
  const fromTab = searchParams?.get('from') === 'shortlist' ? 'shortlist' : 'applicants';
  const candidateId = params.id;
  const applicationId = readVacancyLocation(searchParams).applicationId;
  const queryClient = useQueryClient();
  const router = useRouter();
  const [approvalContainer, setApprovalContainer] = useState<HTMLDivElement | null>(null);
  const [historyContainer, setHistoryContainer] = useState<HTMLDivElement | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const candidateQuery = useQuery({
    queryKey: ['candidate', candidateId],
    queryFn: () => request<CandidateRead>(`/candidates/${candidateId}`),
    retry: 1,
  });

  const candidate = candidateQuery.data;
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

  const linkedVacancies = links.data?.vacancies ?? [];
  const linkedRankings = useQueries({
    queries: linkedVacancies.map((vacancy) => ({
      queryKey: ['ranking', vacancy.id, 'candidate-status', candidateId, candidate?.display_name ?? ''],
      queryFn: ({ signal }: { signal: AbortSignal }) => {
        const search = new URLSearchParams({
          mode: 'all',
          search: candidate?.display_name ?? '',
          limit: '50',
        });
        return request<RankingPage>(`/vacancies/${vacancy.id}/ranking?${search}`, { signal });
      },
      enabled: Boolean(candidate?.display_name) && links.isSuccess,
    })),
  });

  const definitelyUnparsed = Boolean(
    candidate &&
      candidate.approved_profile_version_id == null &&
      links.isSuccess &&
      (links.data.documents.length === 0 ||
        (linkedVacancies.length > 0 &&
          linkedRankings.every((query) => query.isSuccess) &&
          linkedRankings.every((query) => {
            const entry = query.data?.applicants.find((applicant) => applicant.candidate_id === candidateId);
            return entry && (entry.state === 'needs_file' || entry.state === 'no_cv' || entry.state === 'extraction_failed');
          }))),
  );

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
    enabled: candidate?.status === 'active' && links.isSuccess && !definitelyUnparsed,
    retry: 1,
  });

  const profile = definitelyUnparsed ? null : (profileQuery.data ?? null);

  const deletion = useMutation({
    mutationFn: () => request<JobRead>(`/candidates/${candidateId}`, { method: 'DELETE' }),
    onSuccess: (job) => {
      setConfirmDelete(false);
      queryClient.setQueryData(['candidate-deletion', job.id], job);
    },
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
    router.replace(vacancyId ? vacancyHref(vacancyId, { tab: 'overview' }) : '/vacancies');
  }, [deletionStatus, queryClient, router, vacancyId]);

  const missing = candidateQuery.error instanceof ApiError && candidateQuery.error.status === 404;
  const canReview = candidate?.status === 'active' && !deleting && !deletionFailed && deletionStatus !== 'succeeded';
  const linkedVacancyTitle = links.data?.vacancies.find((vacancy) => vacancy.id === vacancyId)?.title;
  const vacancyTitle = vacancyQuery.data?.title ?? linkedVacancyTitle ?? 'Vacancy';

  const reviewLink = vacancyId && applicationId && linkedVacancyTitle
    ? vacancyHref(vacancyId, { tab: fromTab, applicationId })
    : null;
  const breadcrumbs = vacancyId
    ? [{ label: 'Vacancies', href: '/vacancies' }, { label: vacancyTitle, href: vacancyHref(vacancyId, { tab: 'overview' }) }, { label: 'Candidate profile' }]
    : [{ label: 'Vacancies', href: '/vacancies' }, { label: 'Candidate profile' }];

  return (
    <WorkspacePage breadcrumbs={breadcrumbs}>
      {vacancyId && (
        <Link href={vacancyHref(vacancyId, { tab: fromTab })} className="text-link mb-3 inline-flex items-center gap-[7px]">
          <ArrowLeft className="size-[17px]" strokeWidth={1.6} aria-hidden="true" />
          {fromTab === 'shortlist' ? 'Back to shortlist' : 'Back to applicants'}
        </Link>
      )}
      <header className="page-header">
        <div>
          <h1 data-testid="candidate-display-name" className="min-w-0 [overflow-wrap:anywhere]">
            {profile?.pending_display_name || candidate?.display_name || 'Candidate'}
          </h1>
          <p>Candidate profile · Extracted CV data</p>
        </div>
        <div className="action-row" ref={setApprovalContainer}>
          {reviewLink && (
            <Link href={reviewLink} className={buttonVariants({ variant: 'outline' })}>
              <ArrowRight className="size-[17px]" strokeWidth={1.6} aria-hidden="true" /> Review match
            </Link>
          )}
        </div>
      </header>
      {!candidate && candidateQuery.isPending && <p role="status" className="feedback">Loading candidate record…</p>}
      {candidateQuery.isError && deletionStatus !== 'succeeded' && (
        <div className="action-row mb-4">
          <p role="alert" className="feedback feedback-error">
            {missing ? 'This candidate is unavailable.' : 'The candidate could not be loaded.'}
          </p>
          {!missing && <Button variant="outline" disabled={candidateQuery.isFetching} onClick={() => candidateQuery.refetch()}>Retry candidate</Button>}
          <Link href="/vacancies" className="text-link inline-flex items-center max-md:min-h-11">Return to vacancies</Link>
        </div>
      )}

      {candidate && canReview && (
        <div className="workspace-split">
          <section aria-labelledby="profile-review-title">
            <h2 id="profile-review-title" className="section-header">Profile review</h2>
            <div className="workspace-card workspace-section">
            {!definitelyUnparsed && profileQuery.isError && (
              <div className="action-row">
                <p role="alert" className="feedback feedback-error">Could not load the candidate profile.</p>
                <Button variant="outline" disabled={profileQuery.isFetching} onClick={() => profileQuery.refetch()}>Retry loading profile</Button>
              </div>
            )}
            {!definitelyUnparsed && (links.isPending || profileQuery.isPending) && <p role="status">Loading profile…</p>}
            {(definitelyUnparsed || profileQuery.data !== undefined) && (
              <ProfileReview
                candidate={candidate}
                initialProfile={profile}
                approvalContainer={approvalContainer}
                historyContainer={historyContainer}
                onProfileUpdated={(updated) => {
                  queryClient.setQueryData(['profile', candidateId], updated);
                  void queryClient.invalidateQueries({ queryKey: ['candidate', candidateId] });
                }}
              />
            )}
            </div>
          </section>

          <div className="section-stack">
            {links.isError && (
              <div className="action-row">
                <p role="alert" className="feedback feedback-error">CVs and vacancy links could not be loaded.</p>
                <Button variant="outline" disabled={links.isFetching} onClick={() => links.refetch()}>Retry links</Button>
              </div>
            )}
            <section aria-labelledby="original-cvs-title">
              <h2 id="original-cvs-title" className="section-header">Original CVs</h2>
              <div className="workspace-card workspace-section grid gap-2">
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
              {reviewLink && <Link href={reviewLink} className="text-link mt-2">View evidence</Link>}
              </div>
            </section>
            <section aria-labelledby="candidate-vacancies-title">
              <h2 id="candidate-vacancies-title" className="section-header">Linked vacancies</h2>
              <div className="workspace-card workspace-section grid gap-2">
              {links.isPending && <p role="status" className="text-secondary">Loading linked vacancies…</p>}
              {links.isError && <p className="text-secondary">Linked vacancies could not be loaded.</p>}
              {links.data?.vacancies.length === 0 && <p className="text-secondary">No linked vacancies.</p>}
              {!!links.data?.vacancies.length && (
                <ul className="divide-y divide-border">
                  {links.data.vacancies.map((vacancy, index) => {
                    const matchEntry = linkedRankings[index]?.data?.applicants.find(
                      (applicant) => applicant.candidate_id === candidateId,
                    );
                    const statusLabel = linkedStatusText(matchEntry);
                    return (
                      <li key={vacancy.id} className="py-1.5 first:pt-0 last:pb-0">
                        <Link className="row-action text-link inline-flex items-center gap-1.5" href={vacancyHref(vacancy.id, { tab: 'overview' })}>
                          <Briefcase className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                          <span>{vacancy.title}</span>
                        </Link>
                        {statusLabel && <p className="metadata pl-[22px]">{statusLabel}</p>}
                      </li>
                    );
                  })}
                </ul>
              )}
              </div>
            </section>
            {profile && <div ref={setHistoryContainer} />}
          </div>
        </div>
      )}

      {candidate && deletionStatus !== 'succeeded' && (
        <section className="mt-[30px] grid justify-items-start gap-2 border-t border-border pt-4" aria-labelledby="candidate-removal-title">
          <h2 id="candidate-removal-title">Candidate removal</h2>
          <Button type="button" variant="destructive" disabled={deleting} onClick={() => setConfirmDelete(true)}>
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

      {confirmDelete && candidate && (
        <WorkspaceDialog
          label="Permanently delete candidate"
          size="max-w-md"
          dismissible={!deletion.isPending}
          onClose={() => setConfirmDelete(false)}
        >
          <WorkspaceDialogHeader title="Permanently delete candidate" disabled={deletion.isPending} />
          <div className="grid gap-3 px-[22px] py-5">
            <Dialog.Description className="text-sm text-secondary">
              Permanently delete <strong className="text-foreground">{candidate.display_name}</strong>, including their CVs, profile, and all applications?
            </Dialog.Description>
          </div>
          <WorkspaceDialogFooter>
            <Dialog.Close render={<Button type="button" variant="outline" disabled={deletion.isPending} />}>
              Cancel
            </Dialog.Close>
            <Button
              type="button"
              variant="destructive"
              disabled={deletion.isPending}
              onClick={() => deletion.mutate()}
            >
              <Trash2 className="size-4" strokeWidth={1.65} aria-hidden="true" />
              {deletion.isPending ? 'Deleting…' : 'Permanently delete candidate'}
            </Button>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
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
