'use client';

import { useCallback, useState } from 'react';
import type { components } from '@api-types';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { request } from '@/lib/api';
import { reindexRefetchInterval } from '@/lib/polling';
import { Dialog } from '@base-ui/react/dialog';
import { JobStatus } from '@/components/job-status';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';

export type ReindexStatusRead = components['schemas']['ReindexStatusRead'];
type JobRead = components['schemas']['JobRead'];

export function EmbeddingStatus() {
  const queryClient = useQueryClient();
  const [reconciling, setReconciling] = useState(false);
  const [retryGenerationId, setRetryGenerationId] = useState<string | null>(null);
  const refreshIndex = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['reindex-status'] });
  }, [queryClient]);
  const finishRetry = useCallback(() => {
    setReconciling(false);
    refreshIndex();
  }, [refreshIndex]);

  const query = useQuery<ReindexStatusRead>({
    queryKey: ['reindex-status'],
    queryFn: () => request<ReindexStatusRead>('/settings/reindex'),
    refetchInterval: (query) => reindexRefetchInterval(query.state.data),
  });
  const { data } = query;

  const retryMutation = useMutation({
    mutationFn: async () =>
      request<JobRead>('/settings/reindex/retry', {
        method: 'POST',
      }),
    onSuccess: () => {
      setRetryGenerationId(data?.generation_id ?? null);
      setReconciling(true);
      refreshIndex();
    },
  });
  const sameGeneration = Boolean(data?.generation_id && retryGenerationId === data.generation_id);
  const activeReconciling = reconciling && sameGeneration;

  return (
    <section className="grid gap-3 border-t border-border pt-3" aria-labelledby="index-status" data-testid="embedding-status">
      <h3 id="index-status">Indexing status</h3>
      {query.isPending && <p role="status" className="metadata">Loading indexing status…</p>}
      {query.isError && (
        <div className="action-row">
          <p role="alert" className="feedback feedback-error">Indexing status could not be loaded.</p>
          <Button variant="outline" disabled={query.isFetching} onClick={() => query.refetch()}>Retry status</Button>
        </div>
      )}
      {data && !data.generation_id && <p className="text-secondary">No active indexing run.</p>}
      {data?.generation_id && (
        <>
          <div role="status" className="grid gap-1.5 tabular-nums">
            <div className="flex items-center justify-between gap-2">
              <p><strong>{data.ready} of {data.total}</strong> indexed</p>
            </div>
            <div className="progress-track" aria-hidden="true">
              <div
                className="progress-fill"
                style={{ width: `${data.total > 0 ? Math.min(100, Math.round((data.ready / data.total) * 100)) : 0}%` }}
              />
            </div>
            <p className="metadata">{data.pending} pending · {data.running} running · {data.failed} failed</p>
            {(data.pending > 0 || data.running > 0) && <p className="metadata">Indexing in progress.</p>}
          </div>
          {data.failed > 0 && (
            <div className="grid justify-items-start gap-2">
              <p role="status" className="feedback feedback-warning inline-flex items-center gap-2">
                <AlertTriangle className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                <span>Some profiles failed to index.</span>
              </p>
              <Button variant="outline" onClick={() => retryMutation.mutate()} disabled={retryMutation.isPending || activeReconciling}>
                {retryMutation.isPending || activeReconciling ? 'Retrying…' : 'Retry failed profiles'}
              </Button>
            </div>
          )}
          {retryMutation.data && sameGeneration && (
            <div className="action-row">
              <p className="metadata">Indexing retry</p>
              <JobStatus jobId={retryMutation.data.id} initialJob={retryMutation.data} onTerminal={finishRetry} />
            </div>
          )}
          {retryMutation.isError && <p role="alert" className="feedback feedback-error">{retryMutation.error.message}</p>}
        </>
      )}
    </section>
  );
}

export function ReindexConfirmationModal({
  affectedCount,
  onConfirm,
  onCancel,
  isPending,
}: {
  affectedCount: number;
  onConfirm: () => void;
  onCancel: () => void;
  isPending: boolean;
}) {
  return (
    <WorkspaceDialog label="Reindexing required" onClose={onCancel} dismissible={!isPending} size="max-w-md">
      <WorkspaceDialogHeader title="Reindexing required" disabled={isPending} />
      <div className="px-[22px] py-5">
        <Dialog.Description className="text-secondary">
          Changing the embedding model will require reindexing {affectedCount} approved candidate profile{affectedCount === 1 ? '' : 's'}.
          The workspace will rebuild the profile index for the new model.
        </Dialog.Description>
      </div>
      <WorkspaceDialogFooter>
        <Dialog.Close render={<Button variant="outline" disabled={isPending} />}>
          Cancel
        </Dialog.Close>
        <Button onClick={onConfirm} disabled={isPending}>
          {isPending ? 'Reindexing…' : 'Confirm and reindex'}
        </Button>
      </WorkspaceDialogFooter>
    </WorkspaceDialog>
  );
}
