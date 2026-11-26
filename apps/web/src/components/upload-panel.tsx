'use client';

import Link from 'next/link';
import { useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';

type UploadBatch = components['schemas']['UploadBatch'];
type UploadHistory = components['schemas']['UploadHistory'];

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
  ai_not_configured: 'Set up the language model in AI settings, then retry.',
  queue_full: 'The workspace is processing other files. Try again shortly.',
};

export function cvError(code: string | null | undefined) {
  return (code && errors[code]) || 'This CV could not be processed. Retry or choose a readable file.';
}

function makeBatchId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

function planUpload(files: File[]) {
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
  return { batches, next: 0, accepted: 0, rejected: 0 };
}

export function UploadPanel({ vacancyId, onUploadSuccess, disabled = false, llmReady, pickerOpen = true, children }: {
  vacancyId: string;
  onUploadSuccess?: () => void;
  disabled?: boolean;
  llmReady: boolean;
  pickerOpen?: boolean;
  children?: ReactNode;
}) {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const plan = useRef<ReturnType<typeof planUpload> | null>(null);

  const history = useQuery({
    queryKey: ['upload-history', vacancyId],
    queryFn: () => request<UploadHistory>(`/vacancies/${vacancyId}/uploads?limit=10`),
    enabled: showHistory,
  });

  async function upload(event: React.FormEvent) {
    event.preventDefault();
    const current = plan.current;
    if (!current || !selected.length || uploading || disabled || !llmReady) return;
    setUploading(true);
    setError(null);

    try {
      while (current.next < current.batches.length) {
        const { id, files } = current.batches[current.next];
        setAnnouncement(`Uploading batch ${current.next + 1} of ${current.batches.length}…`);
        const body = new FormData();
        for (const file of files) body.append('files', file);
        const batch = await request<UploadBatch>(`/vacancies/${vacancyId}/uploads?batch_id=${id}`, { method: 'POST', body });
        const accepted = batch.receipts.filter((receipt) => receipt.status === 'accepted').length;
        current.accepted += accepted;
        current.rejected += batch.receipts.length - accepted;
        current.next += 1;
        onUploadSuccess?.();
      }
      setAnnouncement(`${current.accepted} uploaded · ${current.rejected} need a readable file`);
      if (fileInput.current) fileInput.current.value = '';
      plan.current = null;
      setSelected([]);
    } catch (failure) {
      const uncertain = !(failure instanceof ApiError) || failure.status === 0 || failure.status >= 500;
      setError(uncertain ? 'The upload response was lost. Choose Upload CVs to resume this selection.' : failure.message);
      setAnnouncement(`${current.accepted} uploaded · ${current.rejected} need a readable file so far`);
    } finally {
      void queryClient.invalidateQueries({ queryKey: ['upload-history', vacancyId] });
      onUploadSuccess?.();
      setUploading(false);
    }
  }

  return (
    <div className="grid gap-3">
      <section id="cv-upload-panel" hidden={!pickerOpen} aria-label="CV upload" className="workspace-card workspace-section grid gap-3">
        <h3>Choose CV files</h3>
        {children}
        {disabled && <p className="metadata">Reopen the vacancy to upload CVs.</p>}
        {!disabled && !llmReady && (
          <p className="text-sm text-secondary">
            Set up a language model in <Link href="/settings" className="text-link">AI settings</Link> to upload CVs.
          </p>
        )}
        <form onSubmit={upload} className="flex min-w-0 flex-wrap items-center gap-3">
          <label htmlFor="cv-upload-input" className="sr-only">CV files</label>
          <input
            id="cv-upload-input" ref={fileInput} type="file" multiple accept={cvFileTypes}
            disabled={uploading || disabled || !llmReady}
            onChange={(event) => {
              const files = Array.from(event.target.files ?? []);
              plan.current = planUpload(files);
              setSelected(files);
              setAnnouncement('');
              setError(null);
            }}
            className="cv-file-input min-w-0 max-w-full"
          />
          <Button type="submit" disabled={uploading || disabled || !llmReady || !selected.length}>Upload CVs</Button>
        </form>
        {selected.length > 0 && (
          <div className="grid gap-1">
            <p className="metadata">{selected.length} {selected.length === 1 ? 'file' : 'files'} selected</p>
            <ul aria-label="Selected CV files" className="max-h-32 list-disc overflow-auto pl-5">
              {selected.map((file, index) => <li key={index}>{file.name}</li>)}
            </ul>
          </div>
        )}
      </section>
      {announcement && <p role="status" className="feedback tabular-nums">{announcement}</p>}
      {error && <p role="alert" className="feedback feedback-error">{error}</p>}
      <details className="workspace-card px-3 text-secondary" onToggle={(event) => setShowHistory(event.currentTarget.open)}>
        <summary className="min-h-8 font-medium">Upload receipts</summary>
        {showHistory && history.isPending && <p className="pb-3" role="status">Loading upload receipts…</p>}
        {history.isError && (
          <div className="action-row pb-3">
            <p role="alert" className="feedback feedback-error">Upload receipts could not be loaded.</p>
            <Button variant="outline" disabled={history.isFetching} onClick={() => history.refetch()}>Retry receipts</Button>
          </div>
        )}
        {history.data?.items.length === 0 && <p className="pb-3">No uploads yet.</p>}
        {history.data && <ul className="grid gap-2 pb-3">
          {history.data.items.map((batch) => {
            const accepted = batch.receipts.filter((receipt) => receipt.status === 'accepted').length;
            return <li key={batch.id}>
              <time dateTime={batch.created_at}>{new Date(batch.created_at).toLocaleString()}</time>
              {' · '}{accepted} accepted · {batch.receipts.length - accepted} need a readable file
              <ul className="mt-1 border-t border-border pt-1">
                {batch.receipts.map((receipt) => (
                  <li key={receipt.ordinal}>
                    <strong>{receipt.filename}</strong>
                    {' · '}{receipt.status === 'accepted' ? 'Accepted' : cvError(receipt.error)}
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
