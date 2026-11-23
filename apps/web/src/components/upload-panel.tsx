'use client';

import Link from 'next/link';
import { useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request, requestAll } from '@/lib/api';
import { jobRefetchInterval } from '@/lib/polling';

type UploadReceipt = components['schemas']['UploadReceipt'];
type UploadBatch = components['schemas']['UploadBatch'];
type UploadBatchRead = components['schemas']['UploadBatchRead'];
type JobRead = components['schemas']['JobRead'];

const rejectionMessages: Record<string, string> = {
  demo_file_not_allowed: 'Only bundled synthetic demo CVs are accepted in this workspace.',
  file_too_large: 'The file exceeds the 10 MiB size limit.',
  unsupported_media_type: 'Upload a valid PDF or DOCX file.',
  invalid_file: 'The file could not be read as a valid PDF or DOCX.',
  invalid_archive: 'The DOCX archive could not be read.',
  zip_unsafe: 'The DOCX archive did not pass the file safety checks.',
  storage_quota_exceeded: 'The workspace document storage limit has been reached.',
};

function receiptError(code?: string | null) {
  return (code && rejectionMessages[code]) || 'The file could not be processed. Check the file and try again.';
}

function makeBatchId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

function ExtractionStatus({ jobId }: { jobId: string }) {
  const job = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => request<JobRead>(`/jobs/${jobId}`),
    refetchInterval: jobRefetchInterval,
  });
  if (job.isError) {
    return (
      <button type="button" className="underline" onClick={() => void job.refetch()}>
        Check extraction status again
      </button>
    );
  }
  const status = job.data?.status ?? 'queued';
  return <span className="rounded bg-[#f4f7f4] px-2 py-0.5 text-[11px]" role="status">Extract: {status}</span>;
}

export function UploadPanel({
  vacancyId,
  onUploadSuccess,
  disabled = false,
  llmReady,
}: {
  vacancyId: string;
  onUploadSuccess?: () => void;
  disabled?: boolean;
  llmReady: boolean;
}) {
  const queryClient = useQueryClient();
  const [selectedFiles, setSelectedFiles] = useState<FileList | null>(null);
  const [uploading, setUploading] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const batchIdRef = useRef<string | null>(null);
  const historyKey = ['upload-history', vacancyId];
  const history = useQuery({
    queryKey: historyKey,
    queryFn: ({ signal }) => requestAll<UploadBatchRead>(`/vacancies/${vacancyId}/uploads`, signal),
  });

  const handleUpload = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedFiles?.length || uploading || disabled || !llmReady) return;

    const batchId = batchIdRef.current ?? makeBatchId();
    batchIdRef.current = batchId;
    setUploading(true);
    setErrorMessage(null);
    setAnnouncement(`Uploading ${selectedFiles.length} file(s)…`);
    const formData = new FormData();
    for (const file of selectedFiles) formData.append('files', file);

    try {
      const batch = await request<UploadBatch>(`/vacancies/${vacancyId}/uploads?batch_id=${batchId}`, {
        method: 'POST',
        body: formData,
      });
      const acceptedCount = batch.receipts.filter((receipt) => receipt.status === 'accepted').length;
      setAnnouncement(`Upload complete. ${acceptedCount} accepted, ${batch.receipts.length - acceptedCount} rejected.`);
      if (fileInputRef.current) fileInputRef.current.value = '';
      setSelectedFiles(null);
      batchIdRef.current = null;
    } catch (error) {
      const uncertain = !(error instanceof ApiError) || error.status === 0 || error.status >= 500;
      setErrorMessage(uncertain
        ? 'The upload response was lost. Check Upload Receipts below or retry the same selection safely.'
        : error.message);
    } finally {
      await queryClient.invalidateQueries({ queryKey: historyKey });
      onUploadSuccess?.();
      setUploading(false);
    }
  };

  const batches = history.data?.filter((batch) => batch.receipts.length > 0) ?? [];
  return (
    <div className="grid gap-4" aria-label="CV Upload Panel">
      <p role="status" className="sr-only">{announcement}</p>
      {!disabled && !llmReady && (
        <p className="text-sm text-[#68746a]">
          Set up a language model in <Link href="/settings" className="text-[#245346] underline">AI settings</Link> to upload CVs.
        </p>
      )}
      <form onSubmit={handleUpload} className="flex flex-wrap items-center gap-3">
        <label htmlFor="cv-upload-input" className="sr-only">CV files</label>
        <input
          id="cv-upload-input"
          ref={fileInputRef}
          type="file"
          multiple
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          disabled={uploading || disabled || !llmReady}
          onChange={(event) => {
            batchIdRef.current = null;
            setSelectedFiles(event.target.files);
            setErrorMessage(null);
          }}
          className="min-w-0 max-w-full text-xs file:mr-3 file:rounded-md file:border file:border-[#dce2d9] file:bg-white file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-[#435245]"
        />
        <Button type="submit" disabled={uploading || disabled || !llmReady || !selectedFiles?.length}>
          {uploading ? 'Uploading…' : 'Upload CVs'}
        </Button>
      </form>
      {errorMessage && <p role="alert" className="text-xs text-[#9e4b3e]">{errorMessage}</p>}
      {history.isError && (
        <p role="alert" className="text-xs text-[#9e4b3e]">
          Could not load upload history.{' '}
          <button type="button" className="underline" onClick={() => void history.refetch()}>Retry history</button>
        </p>
      )}
      {batches.length > 0 && (
        <div className="grid gap-3 border-t border-[#e9ede5] pt-3">
          <h3 className="text-xs font-semibold text-[#6e7f71]">Upload Receipts</h3>
          <ul className="grid gap-3" aria-label="Upload receipts list">
            {batches.flatMap((batch) => batch.receipts.map((receipt: UploadReceipt, index) => (
              <li key={`${batch.id}:${receipt.ordinal}`} className="flex flex-wrap items-center gap-2 rounded border border-[#e9ede5] bg-white p-2.5 text-xs">
                {index === 0 && (
                  <time className="basis-full text-xs text-[#68746a]" dateTime={batch.created_at}>
                    {new Date(batch.created_at).toLocaleString()}
                  </time>
                )}
                <span className="font-medium text-[#2d3a30]">{receipt.filename}</span>
                {receipt.status === 'accepted' ? (
                  <>
                    <span className="rounded bg-[#e8f3ec] px-2 py-0.5 font-medium text-[#245346]">Accepted</span>
                    {receipt.job_id && <ExtractionStatus jobId={receipt.job_id} />}
                    {receipt.candidate_id && (
                      <>
                        <Link href={`/candidates/${receipt.candidate_id}?vacancy_id=${vacancyId}`} className="font-medium text-[#245346] underline">
                          Review profile
                        </Link>
                        <Link href={`/candidates/${receipt.candidate_id}?vacancy_id=${vacancyId}`} className="font-medium text-[#245346] underline">
                          View candidate
                        </Link>
                      </>
                    )}
                  </>
                ) : (
                  <span className="text-[#9e4b3e]">Rejected. {receiptError(receipt.error)}</span>
                )}
              </li>
            )))}
          </ul>
        </div>
      )}
    </div>
  );
}
