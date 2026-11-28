export interface HasStatus {
  status?: string | null;
}

export function jobRefetchInterval(
  queryOrData: { state?: { data?: HasStatus | null } } | HasStatus | null | undefined
): number | false {
  if (!queryOrData) return false;
  const status =
    'state' in queryOrData && queryOrData.state
      ? queryOrData.state.data?.status
      : (queryOrData as HasStatus).status;

  if (status === 'queued' || status === 'running') {
    return 1000;
  }
  return false;
}

export interface ApplicationPendingItem {
  index_status?: string | null;
  latest_job?: { status?: string | null } | null;
}

/**
 * Calculates refetch interval for applications list.
 * Polls at 1000ms only when pending jobs/indexes exist; stops polling (returns false) when idle.
 * Resolves ISSUE-011.
 */
export function applicationsRefetchInterval(
  items: ApplicationPendingItem[] | null | undefined
): number | false {
  if (!items || items.length === 0) return false;
  const hasPending = items.some(
    (app) =>
      app.index_status === 'pending' ||
      app.index_status === 'running' ||
      app.latest_job?.status === 'queued' ||
      app.latest_job?.status === 'running'
  );
  return hasPending ? 1000 : false;
}

export interface ReindexStatusCounts {
  pending?: number;
  running?: number;
}

/**
 * Calculates refetch interval for reindex / embedding status.
 * Polls at 2000ms only when pending or running jobs exist; stops polling (returns false) when complete.
 * Resolves ISSUE-011.
 */
export function reindexRefetchInterval(
  data: ReindexStatusCounts | null | undefined
): number | false {
  if (data && ((data.pending ?? 0) > 0 || (data.running ?? 0) > 0)) {
    return 2000;
  }
  return false;
}

export interface MatchStatusShape {
  profile_id?: string | null;
  correction_profile_id?: string | null;
  criteria_version?: number | null;
  scoring_version?: string | null;
  shortlisted?: boolean;
  review_count?: number;
  pending?: boolean;
}

/**
 * Poll lightweight match status every 2s while pending/correcting, and relax to 10s
 * once settled so full MatchDetail is never re-fetched unless revisions actually change.
 */
export function matchStatusRefetchInterval(
  status: MatchStatusShape | null | undefined,
  hasPendingCorrection: boolean,
  hasError: boolean,
): number | false {
  if (hasError) return false;
  if (!status || status.pending || hasPendingCorrection) {
    return 2000;
  }
  return 10000;
}

export function hasMatchStatusChanged(
  match: {
    profile_id?: string | null;
    correction_profile_id?: string | null;
    criteria_version?: number | null;
    scoring_version?: string | null;
    shortlisted?: boolean;
  } | null | undefined,
  reviewCount: number | undefined,
  status: MatchStatusShape | null | undefined,
): boolean {
  if (!match || !status) return false;
  if ((status.profile_id ?? null) !== (match.profile_id ?? null)) return true;
  if ((status.correction_profile_id ?? null) !== (match.correction_profile_id ?? null)) return true;
  if ((status.criteria_version ?? null) !== (match.criteria_version ?? null)) return true;
  if ((status.scoring_version ?? null) !== (match.scoring_version ?? null)) return true;
  if (Boolean(status.shortlisted) !== Boolean(match.shortlisted)) return true;
  if (
    reviewCount !== undefined &&
    status.review_count !== undefined &&
    status.review_count !== reviewCount
  ) {
    return true;
  }
  return false;
}

const SYNC_CHANNEL = 'talenthire-workspace-sync';

export function notifyWorkspaceSync(topic: string): void {
  if (typeof window === 'undefined') return;
  try {
    if (typeof BroadcastChannel !== 'undefined') {
      const channel = new BroadcastChannel(SYNC_CHANNEL);
      channel.postMessage({ topic, at: Date.now() });
      channel.close();
    }
  } catch {
    // Ignore channel errors in restricted browser environments.
  }
}

export function subscribeWorkspaceSync(onSync: () => void): () => void {
  if (typeof window === 'undefined' || typeof BroadcastChannel === 'undefined') {
    return () => {};
  }
  try {
    const channel = new BroadcastChannel(SYNC_CHANNEL);
    channel.onmessage = () => onSync();
    return () => channel.close();
  } catch {
    return () => {};
  }
}
