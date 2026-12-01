import { afterEach, describe, expect, it, vi } from 'vitest';
import type { components } from '@api-types';
import { loadDashboardRanking, loadVacancyApplicantCounts, projectDashboard, type RankedApplicant } from '../../src/lib/dashboard';

type VacancyRead = components['schemas']['VacancyRead'];
type RankingPage = components['schemas']['RankingPage'];

function makeVacancy(overrides: Partial<VacancyRead> & { id: string }): VacancyRead {
  return {
    title: `Vacancy ${overrides.id}`,
    description: '',
    description_revision: 1,
    status: 'open',
    revision: 1,
    created_at: '2026-11-20T10:00:00Z',
    active_criteria: null,
    active_criteria_version_id: null,
    latest_draft: null,
    ...overrides,
  };
}

function makeCriteria(vacancyId: string, ordinal: number, approvedAt: string | null) {
  return {
    id: `crit-${vacancyId}-${ordinal}`,
    vacancy_id: vacancyId,
    ordinal,
    revision: 1,
    status: 'approved' as const,
    created_at: '2026-11-20T10:00:00Z',
    approved_at: approvedAt,
    criteria: [],
  };
}

function makeApplicant(overrides: Partial<RankedApplicant> & { application_id: string }): RankedApplicant {
  return {
    candidate_id: `cand-${overrides.application_id}`,
    name: `Candidate ${overrides.application_id}`,
    state: 'ranked',
    score: 80,
    rank: 1,
    required_gaps: [],
    shortlisted: false,
    latest_note: null,
    filename: 'cv.pdf',
    job_id: null,
    error: null,
    ...overrides,
  };
}

function makeRankingPage(overrides: Partial<RankingPage> = {}): RankingPage {
  return {
    active_criteria: 1,
    displayed_criteria: 1,
    in_progress: false,
    scoring_version: 'scoring_v1',
    total_matching: 0,
    applicants: [],
    rejected_uploads: [],
    counts: {
      ranked: 0,
      insufficient: 0,
      processing: 0,
      needs_file: 0,
      extraction_failed: 0,
      awaiting_criteria: 0,
      no_cv: 0,
    },
    ...overrides,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('projectDashboard', () => {
  it('returns zero totals when workspace has no vacancies', () => {
    expect(projectDashboard([], [])).toEqual({
      openVacancies: 0,
      ranked: 0,
      processing: 0,
      shortlisted: 0,
      attention: [],
      ready: [],
      readyTotal: 0,
      activity: [],
      partialTopData: false,
    });
  });

  it('keeps ranked/processing zeros when shortlist read is omitted', () => {
    const v1 = makeVacancy({ id: 'v1', active_criteria: makeCriteria('v1', 1, '2026-11-20T12:00:00Z') });
    const result = projectDashboard([v1], [{ vacancyId: 'v1', top: makeRankingPage() }]);
    expect(result).toMatchObject({
      openVacancies: 1,
      ranked: 0,
      processing: 0,
      shortlisted: null,
      partialTopData: false,
    });
  });

  it('marks ranked/processing null and partialTopData true when top read fails', () => {
    const v1 = makeVacancy({ id: 'v1', active_criteria: makeCriteria('v1', 1, '2026-11-20T12:00:00Z') });
    const v2 = makeVacancy({ id: 'v2' });
    const result = projectDashboard(
      [v1, v2],
      [
        {
          vacancyId: 'v1',
          top: makeRankingPage({
            counts: { ranked: 2, insufficient: 0, processing: 1, needs_file: 1, extraction_failed: 0, awaiting_criteria: 0, no_cv: 0 },
          }),
          shortlistCount: 1,
        },
        { vacancyId: 'v2', shortlistCount: 0 },
      ],
    );
    expect(result.openVacancies).toBe(2);
    expect(result.ranked).toBeNull();
    expect(result.processing).toBeNull();
    expect(result.shortlisted).toBe(1);
    expect(result.partialTopData).toBe(true);
    expect(result.attention).toEqual([
      { vacancy: v1, kind: 'needs_file', count: 1 },
      { vacancy: v2, kind: 'criteria' },
    ]);
  });

  it('distinguishes extraction_failed attention from needs_file attention (TH-01)', () => {
    const v1 = makeVacancy({ id: 'v1', active_criteria: makeCriteria('v1', 1, '2026-11-20T12:00:00Z') });
    const result = projectDashboard(
      [v1],
      [
        {
          vacancyId: 'v1',
          top: makeRankingPage({
            counts: {
              ranked: 0,
              insufficient: 0,
              processing: 0,
              needs_file: 1,
              extraction_failed: 2,
              awaiting_criteria: 0,
              no_cv: 0,
            },
          }),
          shortlistCount: 0,
        },
      ],
    );
    expect(result.attention).toEqual([
      { vacancy: v1, kind: 'needs_file', count: 1 },
      { vacancy: v1, kind: 'extraction_failed', count: 2 },
    ]);
  });

  it('scopes totals and attention to open vacancies and excludes closed vacancies', () => {
    const openVac = makeVacancy({ id: 'v1', status: 'open', active_criteria: makeCriteria('v1', 1, '2026-11-20T11:00:00Z') });
    const closedVac = makeVacancy({ id: 'v2', status: 'closed', created_at: '2026-11-22T10:00:00Z' });
    const result = projectDashboard(
      [openVac, closedVac],
      [
        {
          vacancyId: 'v1',
          top: makeRankingPage({
            counts: { ranked: 1, insufficient: 0, processing: 2, needs_file: 0, extraction_failed: 0, awaiting_criteria: 0, no_cv: 0 },
          }),
          shortlistCount: 3,
        },
        {
          vacancyId: 'v2',
          top: makeRankingPage({
            counts: { ranked: 9, insufficient: 0, processing: 4, needs_file: 2, extraction_failed: 0, awaiting_criteria: 0, no_cv: 0 },
            applicants: [makeApplicant({ application_id: 'closed-app', score: 99, rank: 1, shortlisted: false })],
          }),
          shortlistCount: 5,
        },
      ],
    );
    expect(result.openVacancies).toBe(1);
    expect(result.ranked).toBe(1);
    expect(result.processing).toBe(2);
    expect(result.shortlisted).toBe(3);
    expect(result.attention).toEqual([]);
    expect(result.ready).toEqual([]);
    expect(result.activity.map((a) => `${a.vacancy.id}:${a.kind}`)).toEqual([
      'v2:created',
      'v1:criteria_approved',
      'v1:created',
    ]);
  });

  it('includes score 0, excludes shortlisted and stale displayed criteria, and round-robins up to 5', () => {
    const v1 = makeVacancy({ id: 'v1', active_criteria: makeCriteria('v1', 2, '2026-11-21T10:00:00Z') });
    const v2 = makeVacancy({ id: 'v2', active_criteria: makeCriteria('v2', 1, '2026-11-21T11:00:00Z') });
    const vStale = makeVacancy({ id: 'v3', active_criteria: makeCriteria('v3', 3, '2026-11-21T12:00:00Z') });

    const a11 = makeApplicant({ application_id: 'a11', score: 0, rank: 1, shortlisted: false });
    const a12Short = makeApplicant({ application_id: 'a12', score: 95, rank: 2, shortlisted: true });
    const a13 = makeApplicant({ application_id: 'a13', score: 70, rank: 3, shortlisted: false });
    const a14 = makeApplicant({ application_id: 'a14', score: 60, rank: 4, shortlisted: false });

    const a21 = makeApplicant({ application_id: 'a21', score: 90, rank: 1, shortlisted: false });
    const a22 = makeApplicant({ application_id: 'a22', score: 85, rank: 2, shortlisted: false });
    const a23 = makeApplicant({ application_id: 'a23', score: 50, rank: 3, shortlisted: false });

    const aStale = makeApplicant({ application_id: 'a31', score: 100, rank: 1, shortlisted: false });

    const result = projectDashboard(
      [v1, v2, vStale],
      [
        {
          vacancyId: 'v1',
          top: makeRankingPage({
            active_criteria: 2,
            displayed_criteria: 2,
            applicants: [a11, a12Short, a13, a14],
          }),
          shortlistCount: 1,
        },
        {
          vacancyId: 'v2',
          top: makeRankingPage({
            active_criteria: 1,
            displayed_criteria: 1,
            applicants: [a21, a22, a23],
          }),
          shortlistCount: 0,
        },
        {
          vacancyId: 'v3',
          top: makeRankingPage({
            active_criteria: 3,
            displayed_criteria: 2,
            applicants: [aStale],
          }),
          shortlistCount: 0,
        },
      ],
    );

    expect(result.ready.map((r) => `${r.vacancy.id}:${r.applicant.application_id}`)).toEqual([
      'v1:a11',
      'v2:a21',
      'v1:a13',
      'v2:a22',
      'v1:a14',
    ]);
    expect(result.readyTotal).toBe(6);
  });

  it('orders activity by real instant descending with kind and vacancy ID tie-breakers', () => {
    const vB = makeVacancy({
      id: 'b-vac',
      created_at: '2026-11-26T10:00:00Z',
      active_criteria: makeCriteria('b-vac', 1, '2026-11-26T10:00:00Z'),
    });
    const vA = makeVacancy({
      id: 'a-vac',
      created_at: '2026-11-26T12:00:00+02:00', // same instant as 10:00:00Z!
      active_criteria: makeCriteria('a-vac', 1, '2026-11-26T11:00:00Z'),
    });
    const vOld = makeVacancy({
      id: 'c-vac',
      created_at: '2026-11-25T10:00:00Z',
    });

    const result = projectDashboard([vB, vA, vOld], []);
    expect(result.activity.map((item) => `${item.vacancy.id}:${item.kind}:${item.at}`)).toEqual([
      'a-vac:criteria_approved:2026-11-26T11:00:00Z',
      'a-vac:created:2026-11-26T12:00:00+02:00',
      'b-vac:created:2026-11-26T10:00:00Z',
      'b-vac:criteria_approved:2026-11-26T10:00:00Z',
      'c-vac:created:2026-11-25T10:00:00Z',
    ]);
  });
});

describe('loadDashboardRanking', () => {
  it('caps active requests at 4, collects partial settled reads, and stops on abort', async () => {
    let active = 0;
    let maxActive = 0;
    const seenUrls: string[] = [];

    const controller = new AbortController();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        seenUrls.push(url);
        active += 1;
        maxActive = Math.max(maxActive, active);
        await new Promise((resolve) => setTimeout(resolve, 10));
        active -= 1;

        if (url.includes('v2') && url.includes('mode=shortlist')) {
          return new Response('unavailable', { status: 503 });
        }
        return new Response(
          JSON.stringify(
            makeRankingPage({
              total_matching: url.includes('mode=shortlist') ? 2 : 0,
            }),
          ),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }),
    );

    const results = await loadDashboardRanking(['v1', 'v2', 'v3'], controller.signal);
    expect(maxActive).toBeLessThanOrEqual(4);
    expect(seenUrls).toHaveLength(6);
    expect(results[1].top).toBeDefined();
    expect(results[1].shortlistCount).toBeUndefined();
    expect(results[2].shortlistCount).toBe(2);

    // Cancellation stops issuing subsequent batches
    const abortController = new AbortController();
    let abortedFetches = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
        abortedFetches += 1;
        if (abortedFetches === 2) abortController.abort();
        return new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'));
          });
          setTimeout(() => reject(new DOMException('Aborted', 'AbortError')), 5);
        });
      }),
    );

    await expect(
      loadDashboardRanking(['v1', 'v2', 'v3', 'v4', 'v5'], abortController.signal),
    ).rejects.toThrow();
    expect(abortedFetches).toBeLessThan(10);
  });
});

describe('loadVacancyApplicantCounts', () => {
  it('uses the applicant total, preserving zero and omitting unavailable counts', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/offline/')) return new Response(null, { status: 503 });
      return Response.json(makeRankingPage({ total_matching: url.includes('/empty/') ? 0 : 8 }));
    });
    vi.stubGlobal('fetch', fetchMock);

    await expect(loadVacancyApplicantCounts(['open', 'offline', 'empty'], new AbortController().signal))
      .resolves.toEqual({ open: 8, empty: 0 });

    for (const id of ['open', 'offline', 'empty']) {
      expect(fetchMock).toHaveBeenCalledWith(`/api/v1/vacancies/${id}/ranking?mode=all&limit=1`, expect.anything());
    }
  });
});
