'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { ProfileReview } from '@/components/profile-review';
import { ApiError, request } from '@/lib/api';

type CandidateRead = components['schemas']['CandidateRead'];
type ProfileRead = components['schemas']['ProfileRead'];
type JobRead = components['schemas']['JobRead'];

export default function CandidateDetailPage() {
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
    void queryClient.invalidateQueries({ queryKey: ['upload-history'] });
    router.replace(vacancyId ? `/vacancies/${vacancyId}` : '/vacancies');
  }, [deletionStatus, queryClient, router, vacancyId]);

  function removeCandidate() {
    if (window.confirm('Permanently remove this candidate, including their documents, profile, and applications?')) {
      deletion.mutate();
    }
  }

  return (
    <main>
      <header className="masthead">
        <Link href="/" aria-label="TalentVector home" className="wordmark">
          <span className="brand-mark" aria-hidden="true">
            tv
          </span>
          TalentVector
        </Link>
        <nav className="flex items-center gap-5 text-xs text-[#667267]" aria-label="Workspace">
          {vacancyId ? (
            <Link href={`/vacancies/${vacancyId}`} className="font-semibold text-[#245346]">Back to vacancy</Link>
          ) : (
            <Link href="/vacancies" className="font-semibold text-[#245346]">Back to vacancies</Link>
          )}
          <Link href="/vacancies">Vacancies</Link>
          <Link href="/settings">AI settings</Link>
          <span className="local-label">
            <span /> Local workspace
          </span>
        </nav>
      </header>

      <section className="intro">
        <p className="eyebrow">CANDIDATE PROFILE</p>
        <h1>{candidate?.display_name ?? 'Candidate'}</h1>
        <p className="lede">
          {candidate
            ? `Candidate revision ${candidate.revision} · Status: ${candidate.status}`
            : candidateQuery.isPending ? 'Loading candidate record…' : null}
        </p>
      </section>

      {candidateQuery.isError && (
        <section className="workspace-card mb-6">
          <p role="alert" className="p-6 text-sm text-[#9e4b3e]">
            Candidate not found or unavailable.
          </p>
        </section>
      )}

      {candidate && deletionStatus !== 'succeeded' && (
        <section id="candidate-removal" className="workspace-card mb-6 p-6" aria-label="Candidate removal">
          <button
            type="button"
            className="rounded border border-[#9e4b3e] px-3 py-2 text-sm font-semibold text-[#9e4b3e] disabled:opacity-60"
            disabled={deleting}
            onClick={removeCandidate}
          >
            {deleting ? 'Removing candidate…' : deletionFailed || candidate.status === 'deleting'
              ? 'Resume candidate removal'
              : 'Remove candidate'}
          </button>
          {deleting && <p role="status" className="mt-3 text-sm">Candidate removal is in progress.</p>}
          {(deletion.error || deletionFailed) && (
            <p role="alert" className="mt-3 text-sm text-[#9e4b3e]">
              {deletion.error instanceof ApiError
                ? deletion.error.message
                : `Candidate removal could not finish${deletionJob.data?.safe_error ? ` (${deletionJob.data.safe_error})` : ''}.`}
            </p>
          )}
        </section>
      )}

      {candidate && !deleting && !deletionFailed && candidate.status !== 'deleting' && deletionStatus !== 'succeeded' && (
        <div className="mb-20">
          {profileQuery.isError ? (
            <section className="workspace-card grid justify-items-start gap-2 p-6">
              <p role="alert">Could not load the candidate profile.</p>
              <button type="button" className="underline" disabled={profileQuery.isFetching} onClick={() => void profileQuery.refetch()}>
                Retry loading profile
              </button>
            </section>
          ) : profileQuery.isPending ? (
            <p role="status">Loading profile…</p>
          ) : (
            <ProfileReview
              candidate={candidate}
              initialProfile={profile}
              onProfileUpdated={(updated) => {
                queryClient.setQueryData(['profile', candidateId], updated);
                void queryClient.invalidateQueries({ queryKey: ['candidate', candidateId] });
              }}
            />
          )}
        </div>
      )}

      <footer>
        <span>Built around evidence. Guided by people.</span>
        <span>TalentVector / Local-first</span>
      </footer>
    </main>
  );
}
