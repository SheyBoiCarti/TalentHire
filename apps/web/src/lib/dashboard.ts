import type { components } from '@api-types';
import { request } from '@/lib/api';

type VacancyRead = components['schemas']['VacancyRead'];
type RankingPage = components['schemas']['RankingPage'];
export type RankedApplicant = RankingPage['applicants'][number];

export type DashboardRanking = {
  vacancyId: string;
  top?: RankingPage;
  shortlistCount?: number;
};

export type DashboardProjection = {
  openVacancies: number;
  ranked: number | null;
  processing: number | null;
  shortlisted: number | null;
  attention: { vacancy: VacancyRead; kind: 'criteria' | 'needs_file' | 'extraction_failed' | 'no_cv'; count?: number }[];
  ready: { vacancy: VacancyRead; applicant: RankedApplicant }[];
  readyTotal: number;
  activity: { vacancy: VacancyRead; kind: 'created' | 'criteria_approved'; at: string }[];
  partialTopData: boolean;
};

const MAX_CONCURRENT_REQUESTS = 4;

type RankingTask = {
  vacancyId: string;
  kind: 'top' | 'shortlist';
};

export async function loadDashboardRanking(
  vacancyIds: readonly string[],
  signal: AbortSignal,
): Promise<DashboardRanking[]> {
  if (signal.aborted) {
    throw signal.reason ?? new DOMException('Aborted', 'AbortError');
  }
  if (vacancyIds.length === 0) {
    return [];
  }

  const entries = new Map<string, DashboardRanking>();
  const tasks: RankingTask[] = [];
  for (const vacancyId of vacancyIds) {
    entries.set(vacancyId, { vacancyId });
    tasks.push({ vacancyId, kind: 'top' });
    tasks.push({ vacancyId, kind: 'shortlist' });
  }

  let cursor = 0;
  async function worker() {
    while (!signal.aborted) {
      const index = cursor;
      cursor += 1;
      if (index >= tasks.length) return;
      const task = tasks[index];
      const entry = entries.get(task.vacancyId)!;
      try {
        if (task.kind === 'top') {
          entry.top = await request<RankingPage>(
            `/vacancies/${task.vacancyId}/ranking?mode=top&limit=20`,
            { signal },
          );
        } else {
          const page = await request<RankingPage>(
            `/vacancies/${task.vacancyId}/ranking?mode=shortlist&limit=1`,
            { signal },
          );
          entry.shortlistCount = page.total_matching;
        }
      } catch {
        // Individual read failures are omitted so partial results remain usable.
      }
    }
  }

  const workerCount = Math.min(MAX_CONCURRENT_REQUESTS, tasks.length);
  await Promise.all(Array.from({ length: workerCount }, () => worker()));

  if (signal.aborted) {
    throw signal.reason ?? new DOMException('Aborted', 'AbortError');
  }

  return vacancyIds.map((id) => entries.get(id)!);
}

export async function requestAllRanking(
  vacancyId: string,
  search = '',
  signal?: AbortSignal,
): Promise<RankingPage> {
  const limit = 100;
  let offset = 0;
  let first: RankingPage | undefined;
  const applicants: RankedApplicant[] = [];
  const seen = new Set<string>();

  while (true) {
    const query = new URLSearchParams({
      mode: 'all',
      search,
      offset: String(offset),
      limit: String(limit),
    });
    const page = await request<RankingPage>(`/vacancies/${vacancyId}/ranking?${query}`, { signal });
    first ??= page;
    for (const applicant of page.applicants) {
      if (!seen.has(applicant.application_id)) {
        seen.add(applicant.application_id);
        applicants.push(applicant);
      }
    }
    if (page.applicants.length < limit || offset + limit >= page.total_matching) {
      return {
        ...first,
        applicants,
        total_matching: applicants.length,
      };
    }
    offset += limit;
  }
}

export async function loadVacancyApplicantCounts(
  vacancyIds: readonly string[],
  signal: AbortSignal,
): Promise<Record<string, number>> {
  const counts: Record<string, number> = {};
  for (let offset = 0; offset < vacancyIds.length; offset += MAX_CONCURRENT_REQUESTS) {
    signal.throwIfAborted();
    const batch = vacancyIds.slice(offset, offset + MAX_CONCURRENT_REQUESTS);
    const results = await Promise.allSettled(batch.map((id) =>
      request<RankingPage>(`/vacancies/${id}/ranking?mode=all&limit=1`, { signal }),
    ));
    signal.throwIfAborted();
    results.forEach((result, index) => {
      if (result.status === 'fulfilled') counts[batch[index]] = result.value.total_matching;
    });
  }
  return counts;
}

export function projectDashboard(
  vacancies: readonly VacancyRead[],
  rankings: readonly DashboardRanking[],
): DashboardProjection {
  const openList = vacancies.filter((vacancy) => vacancy.status === 'open');
  const rankingByVacancy = new Map(rankings.map((entry) => [entry.vacancyId, entry]));

  let rankedSum = 0;
  let processingSum = 0;
  let shortlistSum = 0;
  let allTopPresent = true;
  let allShortlistPresent = true;

  const attention: DashboardProjection['attention'] = [];
  const queues: { vacancy: VacancyRead; applicants: RankedApplicant[] }[] = [];

  for (const vacancy of openList) {
    const entry = rankingByVacancy.get(vacancy.id);
    const top = entry?.top;

    if (top) {
      rankedSum += top.counts.ranked;
      processingSum += top.counts.processing;
    } else {
      allTopPresent = false;
    }

    if (entry?.shortlistCount !== undefined) {
      shortlistSum += entry.shortlistCount;
    } else {
      allShortlistPresent = false;
    }

    if (!vacancy.active_criteria) {
      attention.push({ vacancy, kind: 'criteria' });
    }
    if (top && top.counts.no_cv > 0) {
      attention.push({ vacancy, kind: 'no_cv', count: top.counts.no_cv });
    }
    if (top && top.counts.needs_file > 0) {
      attention.push({ vacancy, kind: 'needs_file', count: top.counts.needs_file });
    }
    if (top && (top.counts.extraction_failed ?? 0) > 0) {
      attention.push({ vacancy, kind: 'extraction_failed', count: top.counts.extraction_failed });
    }

    if (
      top &&
      vacancy.active_criteria &&
      top.displayed_criteria !== null &&
      top.displayed_criteria === vacancy.active_criteria.ordinal
    ) {
      const eligible = top.applicants.filter(
        (applicant) =>
          applicant.state === 'ranked' &&
          applicant.score !== null &&
          applicant.shortlisted === false,
      );
      if (eligible.length > 0) {
        queues.push({ vacancy, applicants: eligible });
      }
    }
  }

  const ready: DashboardProjection['ready'] = [];
  let round = 0;
  while (ready.length < 5) {
    let addedInRound = false;
    for (const queue of queues) {
      if (round < queue.applicants.length) {
        ready.push({ vacancy: queue.vacancy, applicant: queue.applicants[round] });
        addedInRound = true;
        if (ready.length === 5) break;
      }
    }
    if (!addedInRound) break;
    round += 1;
  }

  const events: DashboardProjection['activity'] = [];
  for (const vacancy of vacancies) {
    events.push({ vacancy, kind: 'created', at: vacancy.created_at });
    if (vacancy.active_criteria?.approved_at) {
      events.push({
        vacancy,
        kind: 'criteria_approved',
        at: vacancy.active_criteria.approved_at,
      });
    }
  }

  events.sort((a, b) => {
    const diff = Date.parse(b.at) - Date.parse(a.at);
    if (diff !== 0) return diff;
    if (a.kind !== b.kind) return a.kind < b.kind ? -1 : 1;
    return a.vacancy.id < b.vacancy.id ? -1 : a.vacancy.id > b.vacancy.id ? 1 : 0;
  });

  const readyTotal = queues.reduce((sum, queue) => sum + queue.applicants.length, 0);

  return {
    openVacancies: openList.length,
    ranked: allTopPresent ? rankedSum : null,
    processing: allTopPresent ? processingSum : null,
    shortlisted: allShortlistPresent ? shortlistSum : null,
    attention,
    ready,
    readyTotal,
    activity: events.slice(0, 5),
    partialTopData: openList.length > 0 && !allTopPresent,
  };
}
