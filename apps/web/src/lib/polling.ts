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
