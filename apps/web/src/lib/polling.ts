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
