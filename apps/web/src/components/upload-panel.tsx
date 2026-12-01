'use client';

import Link from 'next/link';
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, FileText, Upload, X } from 'lucide-react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { WorkspaceDialog } from '@/components/workspace-dialog';
import { ApiError, request } from '@/lib/api';
import { formatDisplayDateTime } from '@/lib/format';

type UploadBatch = components['schemas']['UploadBatch'];
type UploadHistory = components['schemas']['UploadHistory'];
type UploadReceipt = UploadBatch['receipts'][number];

export const cvFileTypes = '.pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document';

const errors: Record<string, string> = {
  demo_file_not_allowed: 'Choose one of the bundled demo CVs.',
  file_too_large: 'The file exceeds 10 MiB. Upload a smaller copy.',
  unsupported_media_type: 'Choose a valid PDF or DOCX file.',
  invalid_archive: 'The DOCX file could not be read. Export it again or upload a PDF.',
  encrypted_pdf: 'The PDF is locked. Upload an unlocked copy.',
  empty_document: 'The file does not contain readable text. Upload a text-based copy.',
  corrupted_document: 'The file is damaged. Upload a readable copy.',
  page_limit_exceeded: 'The PDF exceeds 20 pages. Upload a shorter copy.',
  input_too_large: 'The CV text exceeds the maximum length for extraction. Upload a shorter copy.',
  ai_not_configured: 'Set up the language model in AI settings, then retry.',
  unsupported_model: 'The configured language model rejected this CV extraction request. Check the model in AI settings, then retry.',
  unavailable: 'The language model provider was unavailable or declined this request. Check AI settings or billing, then retry.',
  rate_limited: 'The language model provider rate-limited this request. Retry shortly.',
  invalid_key: 'The language model API key was rejected. Update it in AI settings, then retry.',
  missing_config: 'Language model settings are incomplete. Check AI settings, then retry.',
  invalid_output: 'The language model returned invalid output for this CV. Retry or choose another model in AI settings.',
  lease_expired: 'CV processing timed out. Retry CV extraction.',
  internal_error: 'An unexpected error occurred during CV extraction. Retry CV extraction.',
  duplicate_cv: 'This exact CV is already in this vacancy.',
  queue_full: 'The workspace is processing other files. Try again shortly.',
};

export function cvError(code: string | null | undefined) {
  return (code && errors[code]) || 'This CV could not be processed. Retry or choose a readable file.';
}

function summarizeUploadCounts(
  accepted: number,
  duplicates: number,
  receipts: readonly { receipt: UploadReceipt }[],
  rejectedCount?: number,
) {
  const rejectedReceipts = receipts.filter(({ receipt }) => receipt.status === 'rejected');
  const demoDisallowed = rejectedReceipts.filter(({ receipt }) => receipt.error === 'demo_file_not_allowed').length;
  const totalRejected = rejectedCount ?? rejectedReceipts.length;
  const unreadable = Math.max(0, totalRejected - demoDisallowed);
  const parts = [`${accepted} uploaded`];
  if (duplicates > 0) parts.push(`${duplicates} duplicate`);
  if (demoDisallowed > 0) parts.push(`${demoDisallowed} not allowed in demo mode`);
  if (unreadable > 0 || demoDisallowed === 0) parts.push(`${unreadable} need a readable file`);
  return parts.join(' · ');
}

function makeBatchId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

export function isUncertainUploadFailure(failure: unknown): boolean {
  return !(failure instanceof ApiError) || failure.status === 0 || failure.status >= 500;
}

export function getOrCreateOverrideBatchId(
  pendingOverrides: Record<string, string>,
  receiptKey: string,
  createId: () => string = makeBatchId,
): string {
  if (!pendingOverrides[receiptKey]) {
    pendingOverrides[receiptKey] = createId();
  }
  return pendingOverrides[receiptKey];
}

export function planUpload(files: File[]) {
  const batches: { id: string; files: File[] }[] = [];
  let size = 0;
  for (const file of files) {
    let current = batches.at(-1);
    if (!current || current.files.length === 50 || size + file.size > 190 * 1024 * 1024) {
      current = { id: makeBatchId(), files: [] };
      batches.push(current);
      size = 0;
    }
    current.files.push(file);
    size += file.size;
  }
  return { batches, next: 0, accepted: 0, duplicates: 0, rejected: 0 };
}

export function UploadPanel({
  vacancyId,
  onUploadSuccess,
  disabled = false,
  llmReady,
  pickerOpen = false,
  onClosePicker,
  returnFocusRef,
  children,
}: {
  vacancyId: string;
  onUploadSuccess?: () => void;
  disabled?: boolean;
  llmReady: boolean;
  pickerOpen?: boolean;
  onClosePicker?: () => void;
  returnFocusRef?: RefObject<HTMLElement | null>;
  children?: ReactNode;
}) {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [batchReceipts, setBatchReceipts] = useState<{ batchId: string; receipt: UploadReceipt; file?: File }[]>([]);
  const [hasCommittedBatches, setHasCommittedBatches] = useState(false);
  const [allowingDuplicateKey, setAllowingDuplicateKey] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const plan = useRef<ReturnType<typeof planUpload> | null>(null);
  const committedReceipts = useRef<{ batchId: string; receipt: UploadReceipt; file?: File }[]>([]);
  const overrideBatchIds = useRef<Record<string, string>>({});
  const overrideInFlight = useRef(false);

  const inputDisabled = uploading || disabled || !llmReady;

  useEffect(() => {
    if (!pickerOpen) return;
    const prevent = (event: DragEvent) => {
      event.preventDefault();
    };
    window.addEventListener('dragover', prevent);
    window.addEventListener('drop', prevent);
    return () => {
      window.removeEventListener('dragover', prevent);
      window.removeEventListener('drop', prevent);
    };
  }, [pickerOpen]);

  const history = useQuery({
    queryKey: ['upload-history', vacancyId],
    queryFn: () => request<UploadHistory>(`/vacancies/${vacancyId}/uploads?limit=10`),
    enabled: showHistory,
  });

  function applyFiles(files: File[]) {
    if (inputDisabled) return;
    plan.current = planUpload(files);
    committedReceipts.current = [];
    overrideBatchIds.current = {};
    setHasCommittedBatches(false);
    setSelected(files);
    setAnnouncement('');
    setError(null);
    setBatchReceipts([]);
  }

  function removeFile(index: number) {
    if (uploading || (plan.current && plan.current.next > 0)) return;
    const nextFiles = selected.filter((_, idx) => idx !== index);
    plan.current = nextFiles.length ? planUpload(nextFiles) : null;
    committedReceipts.current = [];
    overrideBatchIds.current = {};
    setHasCommittedBatches(false);
    setSelected(nextFiles);
    if (!nextFiles.length && fileInput.current) fileInput.current.value = '';
  }

  function handleDialogClose() {
    setDragging(false);
    onClosePicker?.();
    requestAnimationFrame(() => returnFocusRef?.current?.focus());
  }

  async function upload(event: React.FormEvent) {
    event.preventDefault();
    const current = plan.current;
    if (!current || !selected.length || inputDisabled) return;
    setUploading(true);
    setError(null);

    const receiptsCollected = [...committedReceipts.current];
    try {
      while (current.next < current.batches.length) {
        const { id, files } = current.batches[current.next];
        setAnnouncement(`Uploading batch ${current.next + 1} of ${current.batches.length}…`);
        const body = new FormData();
        for (const file of files) body.append('files', file);
        const batch = await request<UploadBatch>(`/vacancies/${vacancyId}/uploads?batch_id=${id}`, { method: 'POST', body });
        const accepted = batch.receipts.filter((receipt) => receipt.status === 'accepted').length;
        const duplicates = batch.receipts.filter((receipt) => receipt.status === 'duplicate').length;
        const rejected = batch.receipts.filter((receipt) => receipt.status === 'rejected').length;
        current.accepted += accepted;
        current.duplicates += duplicates;
        current.rejected += rejected;
        receiptsCollected.push(
          ...batch.receipts.map((receipt) => ({
            batchId: id,
            receipt,
            file: files[receipt.ordinal],
          })),
        );
        committedReceipts.current = receiptsCollected;
        current.next += 1;
        setHasCommittedBatches(true);
        onUploadSuccess?.();
      }
      const summary = summarizeUploadCounts(current.accepted, current.duplicates, receiptsCollected, current.rejected);
      setAnnouncement(summary);
      overrideBatchIds.current = {};
      setBatchReceipts(receiptsCollected);
      if (fileInput.current) fileInput.current.value = '';
      committedReceipts.current = [];
      setHasCommittedBatches(false);
      plan.current = null;
      setSelected([]);
      if (current.rejected === 0 && current.duplicates === 0) {
        handleDialogClose();
      }
    } catch (failure) {
      const uncertain = isUncertainUploadFailure(failure);
      setError(uncertain ? 'The upload response was lost. Choose Upload CVs to resume this selection.' : (failure instanceof ApiError ? failure.message : 'Upload failed.'));
      setAnnouncement(`${summarizeUploadCounts(current.accepted, current.duplicates, receiptsCollected, current.rejected)} so far`);
      if (receiptsCollected.length) setBatchReceipts(receiptsCollected);
    } finally {
      void queryClient.invalidateQueries({ queryKey: ['upload-history', vacancyId] });
      onUploadSuccess?.();
      setUploading(false);
    }
  }

  async function uploadDuplicateAnyway(receiptKey: string, file: File) {
    if (overrideInFlight.current || allowingDuplicateKey) return;
    overrideInFlight.current = true;
    setAllowingDuplicateKey(receiptKey);
    setError(null);
    const id = getOrCreateOverrideBatchId(overrideBatchIds.current, receiptKey);
    try {
      const body = new FormData();
      body.append('files', file);
      const batch = await request<UploadBatch>(
        `/vacancies/${vacancyId}/uploads?batch_id=${id}&allow_duplicates=true`,
        { method: 'POST', body },
      );
      delete overrideBatchIds.current[receiptKey];
      const created = batch.receipts[0];
      if (created) {
        setBatchReceipts((prev) =>
          prev.map((entry) =>
            `${entry.batchId}:${entry.receipt.ordinal}` === receiptKey
              ? { batchId: id, receipt: created }
              : entry,
          ),
        );
      }
      void queryClient.invalidateQueries({ queryKey: ['upload-history', vacancyId] });
      onUploadSuccess?.();
    } catch (failure) {
      const uncertain = isUncertainUploadFailure(failure);
      if (!uncertain) {
        delete overrideBatchIds.current[receiptKey];
      }
      setError(
        uncertain
          ? 'The upload response was lost. Choose Upload as separate applicant to retry safely.'
          : failure instanceof ApiError
            ? failure.message
            : 'Could not upload separate applicant.',
      );
    } finally {
      overrideInFlight.current = false;
      setAllowingDuplicateKey(null);
    }
  }

  return (
    <div className="grid gap-3">
      {pickerOpen && (
        <WorkspaceDialog
          label="Upload CVs"
          dismissible={!uploading}
          onClose={handleDialogClose}
        >
          <div
            className="flex min-h-0 flex-1 flex-col"
            onDragOver={(event) => {
              event.preventDefault();
            }}
            onDrop={(event) => {
              event.preventDefault();
            }}
          >
            <div className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
              <div className="min-w-0">
                <Dialog.Title className="text-[18px] leading-6 font-semibold text-foreground">Upload CVs</Dialog.Title>
                <Dialog.Description className="mt-1 text-xs text-secondary">
                  Select or drop PDF and DOCX files to create and evaluate applications.
                </Dialog.Description>
              </div>
              <Dialog.Close
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label="Close upload dialog"
                    title="Close upload dialog"
                    disabled={uploading}
                  />
                }
              >
                <X className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
              </Dialog.Close>
            </div>

            <form
              onSubmit={upload}
              className="flex min-h-0 flex-1 flex-col"
            >
            <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5">
              {children}

              {disabled && (
                <p className="feedback feedback-warning">Reopen the vacancy to upload CVs.</p>
              )}
              {!disabled && !llmReady && (
                <p className="feedback feedback-warning">
                  Set up a language model in <Link href="/settings" className="text-link">AI settings</Link> to upload CVs.
                </p>
              )}

              <div
                aria-label="CV file dropzone"
                onDragOver={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  if (!inputDisabled) setDragging(true);
                }}
                onDragLeave={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  setDragging(false);
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  setDragging(false);
                  if (inputDisabled) return;
                  const dropped = Array.from(event.dataTransfer?.files ?? []);
                  if (dropped.length) applyFiles(dropped);
                }}
                className={`grid justify-items-center gap-2.5 text-center rounded-[5px] border border-dashed px-5 py-[35px] transition-colors ${
                  dragging ? 'border-primary bg-selected' : 'border-control bg-hover'
                }`}
              >
                <div className="flex items-center gap-2 text-sm font-medium text-foreground">
                  <Upload className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                  <span>Choose or drag and drop CV files</span>
                </div>
                <p className="metadata">
                  PDF or DOCX · up to 10 MiB per file, 20 PDF pages, batched up to 50 files or 190 MiB.
                </p>
                <label htmlFor="cv-upload-input" className="sr-only">CV files</label>
                <input
                  id="cv-upload-input"
                  ref={fileInput}
                  type="file"
                  multiple
                  accept={cvFileTypes}
                  disabled={inputDisabled}
                  onChange={(event) => applyFiles(Array.from(event.target.files ?? []))}
                  className="cv-file-input min-w-0 max-w-full"
                />
              </div>

              {selected.length > 0 && (
                <div className="grid gap-2">
                  <p className="metadata tabular-nums">
                    {selected.length} {selected.length === 1 ? 'file' : 'files'} selected
                  </p>
                  <ul aria-label="Selected CV files" className="max-h-40 divide-y divide-border overflow-auto border-y border-border">
                    {selected.map((file, index) => (
                      <li key={`${file.name}-${index}`} className="flex items-center justify-between gap-2 py-2 text-xs">
                        <span className="inline-flex min-w-0 items-center gap-2 truncate text-foreground">
                          <FileText className="size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                          <span className="truncate">{file.name}</span>
                        </span>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          aria-label={`Remove ${file.name}`}
                          title={`Remove ${file.name}`}
                          disabled={uploading || hasCommittedBatches}
                          onClick={() => removeFile(index)}
                        >
                          <X className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
                        </Button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {announcement && <p role="status" className="feedback tabular-nums">{announcement}</p>}
              {error && <p role="alert" className="feedback feedback-error">{error}</p>}

              {batchReceipts.length > 0 && (
                <div className="grid gap-1.5 border-t border-border pt-3">
                  <p className="text-xs font-semibold text-foreground">Submitted batch receipts</p>
                  <ul className="divide-y divide-border text-xs">
                    {batchReceipts.map(({ batchId, receipt, file }) => {
                      const key = `${batchId}:${receipt.ordinal}`;
                      const isDup = receipt.status === 'duplicate';
                      return (
                        <li key={key} className="grid gap-1.5 py-2">
                          <div className="flex items-start justify-between gap-2">
                            <span className="inline-flex min-w-0 items-center gap-1.5 font-medium text-foreground [overflow-wrap:anywhere]">
                              {receipt.status === 'accepted' ? (
                                <CheckCircle2 className="size-3.5 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                              ) : (
                                <AlertTriangle className={`size-3.5 shrink-0 ${isDup ? 'text-icon' : 'text-danger'}`} strokeWidth={1.65} aria-hidden="true" />
                              )}
                              <span>{receipt.filename}</span>
                            </span>
                            <span className={receipt.status === 'accepted' ? 'text-secondary' : isDup ? 'font-medium text-foreground' : 'font-medium text-danger'}>
                              {receipt.status === 'accepted'
                                ? 'Accepted'
                                : isDup
                                  ? 'Already uploaded in this vacancy'
                                  : cvError(receipt.error)}
                            </span>
                          </div>
                          {isDup && (
                            <div className="flex flex-wrap items-center gap-3 pl-5">
                              {receipt.application_id && (
                                <Link
                                  href={`/vacancies/${vacancyId}?tab=applicants&application=${receipt.application_id}`}
                                  className="text-link"
                                  onClick={handleDialogClose}
                                >
                                  View existing applicant
                                </Link>
                              )}
                              {file && (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={allowingDuplicateKey !== null}
                                  onClick={() => void uploadDuplicateAnyway(key, file)}
                                >
                                  {allowingDuplicateKey === key ? 'Uploading…' : 'Upload as separate applicant'}
                                </Button>
                              )}
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border px-[22px] py-[15px]">
              <Dialog.Close render={<Button type="button" variant="outline" disabled={uploading} />}>
                {hasCommittedBatches ? 'Close' : 'Cancel'}
              </Dialog.Close>
              <Button type="submit" disabled={inputDisabled || !selected.length}>
                <Upload className="size-4" strokeWidth={1.65} aria-hidden="true" />
                {uploading ? 'Uploading…' : 'Upload CVs'}
              </Button>
            </div>
          </form>
          </div>
        </WorkspaceDialog>
      )}

      {!pickerOpen && announcement && <p role="status" className="feedback tabular-nums">{announcement}</p>}
      {!pickerOpen && error && <p role="alert" className="feedback feedback-error">{error}</p>}

      <details className="workspace-card px-4 text-secondary" onToggle={(event) => setShowHistory(event.currentTarget.open)}>
        <summary className="min-h-10 font-medium text-foreground">Upload receipts</summary>
        {showHistory && history.isPending && <p className="pb-3" role="status">Loading upload receipts…</p>}
        {history.isError && (
          <div className="action-row pb-3">
            <p role="alert" className="feedback feedback-error">Upload receipts could not be loaded.</p>
            <Button variant="outline" disabled={history.isFetching} onClick={() => history.refetch()}>Retry receipts</Button>
          </div>
        )}
        {history.data?.items.length === 0 && <p className="pb-3">No uploads yet.</p>}
        {history.data && <ul className="grid gap-3 pb-3">
          {history.data.items.map((batch) => {
            const accepted = batch.receipts.filter((receipt) => receipt.status === 'accepted').length;
            const duplicates = batch.receipts.filter((receipt) => receipt.status === 'duplicate').length;
            const demoDisallowed = batch.receipts.filter((receipt) => receipt.status === 'rejected' && receipt.error === 'demo_file_not_allowed').length;
            const unreadable = batch.receipts.filter((receipt) => receipt.status === 'rejected' && receipt.error !== 'demo_file_not_allowed').length;
            return <li key={batch.id}>
              <time dateTime={batch.created_at}>{formatDisplayDateTime(batch.created_at)}</time>
              {' · '}{accepted} accepted
              {duplicates > 0 ? ` · ${duplicates} duplicate` : ''}
              {demoDisallowed > 0 ? ` · ${demoDisallowed} not allowed in demo mode` : ''}
              {(unreadable > 0 || demoDisallowed === 0) ? ` · ${unreadable} need a readable file` : ''}
              <ul className="mt-1 border-t border-border pt-1">
                {batch.receipts.map((receipt) => (
                  <li key={receipt.ordinal}>
                    <strong>{receipt.filename}</strong>
                    {' · '}
                    {receipt.status === 'accepted'
                      ? 'Accepted'
                      : receipt.status === 'duplicate'
                        ? 'Already uploaded in this vacancy'
                        : cvError(receipt.error)}
                  </li>
                ))}
              </ul>
            </li>;
          })}
        </ul>}
      </details>
    </div>
  );
}
