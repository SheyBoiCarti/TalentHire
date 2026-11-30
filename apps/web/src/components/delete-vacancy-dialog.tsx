'use client';

import { Dialog } from '@base-ui/react/dialog';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';
import { ApiError, requestVoid } from '@/lib/api';

export interface DeleteVacancyDialogProps {
  vacancy: { id: string; title: string };
  onClose: () => void;
  onDeleted: (vacancy: { id: string; title: string }) => void;
}

export function DeleteVacancyDialog({ vacancy, onClose, onDeleted }: DeleteVacancyDialogProps) {
  const queryClient = useQueryClient();

  const deletion = useMutation({
    mutationFn: () => requestVoid(`/vacancies/${vacancy.id}`, { method: 'DELETE' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard-ranking'] });
      void queryClient.invalidateQueries({ queryKey: ['candidate-links'] });
      queryClient.removeQueries({ queryKey: ['vacancy', vacancy.id] });
      queryClient.removeQueries({ queryKey: ['ranking', vacancy.id] });
      queryClient.removeQueries({ queryKey: ['match', vacancy.id] });
      queryClient.removeQueries({ queryKey: ['vacancy-suggestions', vacancy.id] });
      queryClient.removeQueries({ queryKey: ['upload-history', vacancy.id] });
      onDeleted(vacancy);
    },
    onError: (failure) => {
      if (failure instanceof ApiError && failure.status === 404) {
        void queryClient.invalidateQueries({ queryKey: ['vacancies'] });
      }
    },
  });

  return (
    <WorkspaceDialog
      label="Delete vacancy"
      size="max-w-md"
      dismissible={!deletion.isPending}
      onClose={onClose}
    >
      <WorkspaceDialogHeader title="Delete vacancy" disabled={deletion.isPending} />
      <div className="grid gap-3 px-[22px] py-5">
        <p className="font-semibold text-foreground [overflow-wrap:anywhere]">
          Remove &ldquo;{vacancy.title}&rdquo;?
        </p>
        <Dialog.Description className="text-sm text-secondary">
          This permanently removes the vacancy, its criteria, applications, rankings, and review history. Candidate profiles and CVs remain available.
        </Dialog.Description>
        {deletion.isError && (
          <p role="alert" className="feedback feedback-error">
            {deletion.error instanceof ApiError ? deletion.error.message : 'Deleting the vacancy failed.'}
          </p>
        )}
      </div>
      <WorkspaceDialogFooter>
        <Dialog.Close render={<Button type="button" variant="outline" disabled={deletion.isPending} />}>
          Cancel
        </Dialog.Close>
        <Button
          type="button"
          variant="destructive"
          disabled={deletion.isPending}
          onClick={() => deletion.mutate()}
        >
          <Trash2 className="size-4" strokeWidth={1.65} aria-hidden="true" />
          {deletion.isPending ? 'Deleting…' : 'Delete vacancy'}
        </Button>
      </WorkspaceDialogFooter>
    </WorkspaceDialog>
  );
}
