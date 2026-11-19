'use client';

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';

type ReviewRead = components['schemas']['ReviewRead'];

export interface ReviewActionsProps {
  applicationId: string;
  vacancyId: string;
  currentShortlist?: boolean | null;
  onSuccess?: () => void;
}

export function ReviewActions({
  applicationId,
  vacancyId,
  currentShortlist,
  onSuccess,
}: ReviewActionsProps) {
  const queryClient = useQueryClient();
  const [decision, setDecision] = useState<'shortlist' | 'reject' | 'note_only'>('note_only');
  const [reason, setReason] = useState('');
  const [note, setNote] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const reviewsQuery = useQuery({
    queryKey: ['reviews', applicationId],
    queryFn: () => request<ReviewRead[]>(`/applications/${applicationId}/reviews`),
  });

  const submitReview = useMutation({
    mutationFn: () => {
      let shortlistedVal: boolean | null = null;
      if (decision === 'shortlist') shortlistedVal = true;
      if (decision === 'reject') shortlistedVal = false;
      if (decision === 'note_only') shortlistedVal = null;

      const isChanging =
        shortlistedVal !== null &&
        (currentShortlist === null || currentShortlist === undefined || currentShortlist !== shortlistedVal);

      if (isChanging && !reason.trim()) {
        throw new Error('Reason is required when changing shortlist status.');
      }

      return request<ReviewRead>(`/applications/${applicationId}/review`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          shortlisted: shortlistedVal,
          note,
          reason,
        }),
      });
    },
    onSuccess: () => {
      setSuccessMessage('Review recorded.');
      setErrorMessage(null);
      setNote('');
      setReason('');
      setDecision('note_only');
      void queryClient.invalidateQueries({ queryKey: ['applications', vacancyId] });
      void queryClient.invalidateQueries({ queryKey: ['reviews', applicationId] });
      onSuccess?.();
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
          ? err.message
          : 'Failed to record review action.';
      setErrorMessage(msg);
      setSuccessMessage(null);
    },
  });

  const isChangingStatus =
    decision !== 'note_only' &&
    ((decision === 'shortlist' && currentShortlist !== true) ||
      (decision === 'reject' && currentShortlist !== false));

  const history = reviewsQuery.data ?? [];

  return (
    <section className="grid gap-4 rounded-lg border border-[#e5ebe2] bg-white p-4" aria-label="Manual review">
      <h3 className="text-sm font-semibold uppercase tracking-wider text-[#183930]">
        Manual Review & Notes
      </h3>

      <form
        className="grid gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (!submitReview.isPending) {
            submitReview.mutate();
          }
        }}
      >
        <fieldset className="grid gap-1.5">
          <legend className="text-xs font-semibold text-[#6e7f71]">Decision</legend>
          <div className="flex flex-wrap gap-4 text-xs">
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="radio"
                name="decision"
                value="shortlist"
                checked={decision === 'shortlist'}
                onChange={() => setDecision('shortlist')}
                className="text-[#245346] focus:ring-[#53816e]"
              />
              <span className="font-medium text-[#245346]">Shortlist</span>
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="radio"
                name="decision"
                value="reject"
                checked={decision === 'reject'}
                onChange={() => setDecision('reject')}
                className="text-[#9e4b3e] focus:ring-[#9e4b3e]"
              />
              <span className="font-medium text-[#9e4b3e]">Reject</span>
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="radio"
                name="decision"
                value="note_only"
                checked={decision === 'note_only'}
                onChange={() => setDecision('note_only')}
                className="text-[#6e7f71] focus:ring-[#6e7f71]"
              />
              <span className="text-[#6e7f71]">Note only (Clear / preserve status)</span>
            </label>
          </div>
        </fieldset>

        {isChangingStatus && (
          <div className="grid gap-1">
            <label htmlFor="review-reason" className="text-xs font-semibold text-[#6e7f71]">
              Decision reason <span className="text-[#9e4b3e]">*</span>
            </label>
            <input
              id="review-reason"
              type="text"
              required
              maxLength={2000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Explain the reason for shortlisting or rejecting"
              className="w-full rounded border border-[#c2ccc1] px-3 py-1.5 text-xs text-[#183930] placeholder:text-[#8c988e] focus:border-[#53816e] focus:outline-none"
            />
          </div>
        )}

        <div className="grid gap-1">
          <label htmlFor="review-note" className="text-xs font-semibold text-[#6e7f71]">
            Note (optional)
          </label>
          <textarea
            id="review-note"
            rows={3}
            maxLength={10000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Add internal recruiter notes…"
            className="w-full rounded border border-[#c2ccc1] px-3 py-1.5 text-xs text-[#183930] placeholder:text-[#8c988e] focus:border-[#53816e] focus:outline-none"
          />
        </div>

        {errorMessage && (
          <p role="alert" className="text-xs font-medium text-[#9e4b3e]">
            {errorMessage}
          </p>
        )}
        {successMessage && (
          <p role="status" className="text-xs font-medium text-[#245346]">
            {successMessage}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <Button
            type="submit"
            size="sm"
            disabled={submitReview.isPending || (isChangingStatus && !reason.trim())}
          >
            {submitReview.isPending ? 'Saving…' : 'Save decision & note'}
          </Button>
        </div>
      </form>

      {history.length > 0 && (
        <div className="border-t border-[#e5ebe2] pt-3">
          <h4 className="mb-2 text-xs font-semibold text-[#6e7f71]">Review History ({history.length})</h4>
          <div className="grid gap-2">
            {history.map((item) => (
              <div
                key={item.id}
                className="rounded border border-[#edf1ea] bg-[#fafcf9] p-2.5 text-xs text-[#183930]"
              >
                <div className="flex items-center justify-between gap-2 border-b border-[#edf1ea] pb-1">
                  <div>
                    {item.shortlisted === true ? (
                      <span className="rounded bg-[#e9f5ed] px-1.5 py-0.5 text-[11px] font-semibold text-[#245346]">
                        Shortlisted
                      </span>
                    ) : item.shortlisted === false ? (
                      <span className="rounded bg-[#fdf4ee] px-1.5 py-0.5 text-[11px] font-semibold text-[#9e4b3e]">
                        Not shortlisted
                      </span>
                    ) : (
                      <span className="rounded bg-[#f2f4f1] px-1.5 py-0.5 text-[11px] font-semibold text-[#6e7f71]">
                        Note
                      </span>
                    )}
                  </div>
                  <time className="text-[11px] text-[#8c988e]">{item.created_at}</time>
                </div>
                {item.reason && (
                  <p className="mt-1 font-medium text-[#2c5e43]">
                    Reason: <span className="font-normal text-[#183930]">{item.reason}</span>
                  </p>
                )}
                {item.note && (
                  <p className="mt-1 whitespace-pre-wrap text-[#4f6b5c]">
                    {item.note}
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
