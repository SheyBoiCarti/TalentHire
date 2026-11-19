'use client';

import Link from 'next/link';
import { useParams, useSearchParams } from 'next/navigation';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '../../../../../../packages/api-types';
import { ProfileReview } from '@/components/profile-review';
import { ApiError, request } from '@/lib/api';

type CandidateRead = components['schemas']['CandidateRead'];
type ProfileRead = components['schemas']['ProfileRead'];

export default function CandidateDetailPage() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const vacancyId = searchParams?.get('vacancy_id');
  const candidateId = params.id;
  const queryClient = useQueryClient();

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
            <Link href="/vacancies" className="font-semibold text-[#245346]">Back to vacancy</Link>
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
            : 'Loading candidate record…'}
        </p>
      </section>

      {candidateQuery.isError && (
        <section className="workspace-card mb-6">
          <p role="alert" className="p-6 text-sm text-[#9e4b3e]">
            Candidate not found or unavailable.
          </p>
        </section>
      )}

      {candidate && (
        <div className="mb-20">
          <ProfileReview
            candidate={candidate}
            initialProfile={profile}
            onProfileUpdated={() => {
              void queryClient.invalidateQueries({ queryKey: ['candidate', candidateId] });
              void queryClient.invalidateQueries({ queryKey: ['profile', candidateId] });
            }}
          />
        </div>
      )}

      <footer>
        <span>Built around evidence. Guided by people.</span>
        <span>TalentVector / Local-first</span>
      </footer>
    </main>
  );
}
