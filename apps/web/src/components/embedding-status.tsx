'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { request } from '@/lib/api';
import { reindexRefetchInterval } from '@/lib/polling';
import { useEscapeKey } from '@/lib/use-escape-key';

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

  const { data, isLoading, isError } = useQuery<ReindexStatusRead>({
    queryKey: ['reindex-status'],
    queryFn: () => request<ReindexStatusRead>('/settings/reindex'),
    refetchInterval: (query) => {
      const d = query.state.data;
      return reindexRefetchInterval(d);
    },
  });

  const retryMutation = useMutation({
    mutationFn: async () =>
      request<JobRead>('/settings/reindex/retry', {
        method: 'POST',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['reindex-status'] });
    },
  });

  if (isLoading) {
    return (
      <div className="rounded-md border border-[#e4e9df] bg-[#fbfbf8] p-4 text-xs text-[#68746a]">
        Loading embedding status...
      </div>
    );
  }

  if (isError || !data || !data.generation_id) {
    return null;
  }

  const { ready, pending, running, failed, total } = data;
  const inProgress = pending > 0 || running > 0;
  const percent = total > 0 ? Math.round((ready / total) * 100) : 100;

  return (
    <div className="grid gap-3 rounded-md border border-[#e4e9df] bg-[#fbfbf8] p-4 text-xs" data-testid="embedding-status">
      <div className="flex items-center justify-between">
        <span className="font-semibold text-[#3b4b3d]">INDEXING STATUS</span>
        <span className="text-[#68746a]">
          {ready} of {total} indexed ({percent}%)
        </span>
      </div>

      <div className="h-2 w-full overflow-hidden rounded-full bg-[#e4e9df]">
        <div
          className={`h-full transition-all duration-300 ${
            failed > 0 ? 'bg-[#c55348]' : inProgress ? 'bg-[#53816e] animate-pulse' : 'bg-[#53816e]'
          }`}
          style={{ width: `${percent}%` }}
        />
      </div>

      <div className="flex flex-wrap gap-4 text-[#68746a]">
        <span>Ready: <strong className="text-[#3b4b3d]">{ready}</strong></span>
        <span>Pending: <strong className="text-[#3b4b3d]">{pending}</strong></span>
        <span>Running: <strong className="text-[#3b4b3d]">{running}</strong></span>
        {failed > 0 && (
          <span className="font-semibold text-[#c55348]">
            Failed: {failed}
          </span>
        )}
      </div>

      {inProgress && (
        <div className="rounded bg-[#f0f4ee] p-2 text-[#465a49]">
          Indexing in progress. Candidate evaluation is disabled until the active profile index is ready.
        </div>
      )}

      {failed > 0 && (
        <div className="flex items-center justify-between rounded bg-[#fdf2f1] p-2 text-[#a8382f]">
          <span>Some profiles failed to index.</span>
          <Button
            size="xs"
            variant="destructive"
            onClick={() => retryMutation.mutate()}
            disabled={retryMutation.isPending}
          >
            {retryMutation.isPending ? 'Retrying...' : 'Retry Failed'}
          </Button>
        </div>
      )}
    </div>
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
  useEscapeKey(isPending ? undefined : onCancel);
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-reindex-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
    >
      <div className="w-full max-w-md rounded-lg border border-[#dce2d9] bg-white p-6 shadow-xl">
        <h2 id="confirm-reindex-title" className="text-base font-semibold text-[#1e2a20]">
          Reindexing Required
        </h2>
        <p className="mt-2 text-sm text-[#465a49]">
          Changing the embedding model will require reindexing {affectedCount} approved candidate profile{affectedCount === 1 ? '' : 's'}.
          All existing candidate evaluations will be invalidated until reindexed.
        </p>
        <div className="mt-6 flex justify-end gap-3">
          <Button variant="outline" onClick={onCancel} disabled={isPending}>
            Cancel
          </Button>
          <Button onClick={onConfirm} disabled={isPending}>
            {isPending ? 'Reindexing...' : 'Confirm and Reindex'}
          </Button>
        </div>
      </div>
    </div>
  );
}
