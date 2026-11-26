'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { request } from '@/lib/api';
import { reindexRefetchInterval } from '@/lib/polling';
import { Dialog } from '@base-ui/react/dialog';
import { WorkspaceDialog } from '@/components/workspace-dialog';

export interface ReindexStatusRead {
  pending: number;
  running: number;
  ready: number;
  failed: number;
  total: number;
  generation_id: string | null;
}

interface JobRead {
  id: string;
  kind: string;
  status: string;
}

export function EmbeddingStatus() {
  const queryClient = useQueryClient();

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
      void queryClient.invalidateQueries({ queryKey: ['reindex-status'] });
    },
  });

  return (
    <section className="grid gap-3 rounded border border-border bg-background p-3" aria-labelledby="index-status" data-testid="embedding-status">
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
          <div role="status" className="grid gap-1 tabular-nums">
            <p><strong>{data.ready} of {data.total}</strong> indexed</p>
            <p className="metadata">{data.pending} pending · {data.running} running · {data.failed} failed</p>
            {(data.pending > 0 || data.running > 0) && <p className="metadata">Indexing in progress.</p>}
          </div>
          {data.failed > 0 && (
            <div className="grid justify-items-start gap-2">
              <p className="feedback feedback-warning">Some profiles failed to index.</p>
              <Button variant="outline" onClick={() => retryMutation.mutate()} disabled={retryMutation.isPending}>
                {retryMutation.isPending ? 'Retrying…' : 'Retry failed profiles'}
              </Button>
            </div>
          )}
          {retryMutation.isSuccess && <p role="status" className="metadata">Indexing retry queued.</p>}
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
      <div className="workspace-section grid gap-3">
        <Dialog.Title className="text-base font-semibold">Reindexing required</Dialog.Title>
        <Dialog.Description className="text-secondary">
          Changing the embedding model will require reindexing {affectedCount} approved candidate profile{affectedCount === 1 ? '' : 's'}.
          The workspace will rebuild the profile index for the new model.
        </Dialog.Description>
        <div className="action-row justify-end">
          <Dialog.Close render={<Button variant="outline" disabled={isPending} />}>
            Cancel
          </Dialog.Close>
          <Button onClick={onConfirm} disabled={isPending}>
            {isPending ? 'Reindexing…' : 'Confirm and reindex'}
          </Button>
        </div>
      </div>
    </WorkspaceDialog>
  );
}
