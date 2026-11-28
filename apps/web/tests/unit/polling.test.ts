import { describe, expect, it } from 'vitest';
import {
  applicationsRefetchInterval,
  hasMatchStatusChanged,
  jobRefetchInterval,
  matchStatusRefetchInterval,
  reindexRefetchInterval,
} from '../../src/lib/polling';

describe('applicationsRefetchInterval (ISSUE-011)', () => {
  it('returns false when items list is empty or null (stops polling)', () => {
    expect(applicationsRefetchInterval([])).toBe(false);
    expect(applicationsRefetchInterval(null)).toBe(false);
    expect(applicationsRefetchInterval(undefined)).toBe(false);
  });

  it('returns 1000 when an application index_status is pending', () => {
    const items = [{ index_status: 'pending', latest_job: null }];
    expect(applicationsRefetchInterval(items)).toBe(1000);
  });

  it('returns 1000 when an application index_status is running', () => {
    const items = [{ index_status: 'running', latest_job: null }];
    expect(applicationsRefetchInterval(items)).toBe(1000);
  });

  it('returns 1000 when an application has a queued job', () => {
    const items = [
      { index_status: 'ready', latest_job: { status: 'queued' } },
    ];
    expect(applicationsRefetchInterval(items)).toBe(1000);
  });

  it('returns 1000 when an application has a running job', () => {
    const items = [
      { index_status: 'ready', latest_job: { status: 'running' } },
    ];
    expect(applicationsRefetchInterval(items)).toBe(1000);
  });

  it('returns false when all applications are settled (ready/failed/succeeded) with no pending work', () => {
    const items = [
      { index_status: 'ready', latest_job: { status: 'succeeded' } },
      { index_status: 'failed', latest_job: { status: 'failed' } },
      { index_status: 'unconfigured', latest_job: null },
    ];
    expect(applicationsRefetchInterval(items)).toBe(false);
  });
});

describe('reindexRefetchInterval (ISSUE-011)', () => {
  it('returns false when data is null or undefined (stops polling)', () => {
    expect(reindexRefetchInterval(null)).toBe(false);
    expect(reindexRefetchInterval(undefined)).toBe(false);
  });

  it('returns false when pending and running are both 0 (stops polling)', () => {
    expect(reindexRefetchInterval({ pending: 0, running: 0 })).toBe(false);
  });

  it('returns 2000 when pending > 0', () => {
    expect(reindexRefetchInterval({ pending: 3, running: 0 })).toBe(2000);
  });

  it('returns 2000 when running > 0', () => {
    expect(reindexRefetchInterval({ pending: 0, running: 1 })).toBe(2000);
  });

  it('returns 2000 when both pending and running > 0', () => {
    expect(reindexRefetchInterval({ pending: 2, running: 2 })).toBe(2000);
  });
});

describe('jobRefetchInterval', () => {
  it('returns 1000 for queued or running jobs', () => {
    expect(jobRefetchInterval({ status: 'queued' })).toBe(1000);
    expect(jobRefetchInterval({ status: 'running' })).toBe(1000);
  });

  it('returns false for terminal or missing job statuses', () => {
    expect(jobRefetchInterval({ status: 'succeeded' })).toBe(false);
    expect(jobRefetchInterval({ status: 'failed' })).toBe(false);
    expect(jobRefetchInterval({ status: 'cancelled' })).toBe(false);
    expect(jobRefetchInterval(null)).toBe(false);
    expect(jobRefetchInterval(undefined)).toBe(false);
  });
});

describe('matchStatusRefetchInterval and hasMatchStatusChanged (TH-13)', () => {
  it('polls lightweight match status at 2s while pending or correcting and relaxes to 10s when settled', () => {
    expect(matchStatusRefetchInterval(undefined, false, false)).toBe(2000);
    expect(matchStatusRefetchInterval({ pending: true }, false, false)).toBe(2000);
    expect(matchStatusRefetchInterval({ pending: false }, true, false)).toBe(2000);
    expect(matchStatusRefetchInterval({ pending: false }, false, false)).toBe(10000);
    expect(matchStatusRefetchInterval({ pending: true }, true, true)).toBe(false);
  });

  it('detects revision, shortlist, and review count changes without refetching unchanged matches', () => {
    const baseMatch = {
      profile_id: 'p1',
      correction_profile_id: 'p1',
      criteria_version: 1,
      scoring_version: 'rules_v5:automatic_v2',
      shortlisted: false,
    };
    const unchanged = {
      ...baseMatch,
      review_count: 1,
      pending: false,
    };
    expect(hasMatchStatusChanged(baseMatch, 1, unchanged)).toBe(false);
    expect(hasMatchStatusChanged(baseMatch, 1, { ...unchanged, profile_id: 'p2' })).toBe(true);
    expect(hasMatchStatusChanged(baseMatch, 1, { ...unchanged, criteria_version: 2 })).toBe(true);
    expect(hasMatchStatusChanged(baseMatch, 1, { ...unchanged, shortlisted: true })).toBe(true);
    expect(hasMatchStatusChanged(baseMatch, 1, { ...unchanged, review_count: 2 })).toBe(true);
  });
});
