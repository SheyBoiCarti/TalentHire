'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';

type UploadReceipt = components['schemas']['UploadReceipt'];
type UploadBatch = components['schemas']['UploadBatch'];
type JobRead = components['schemas']['JobRead'];

export interface UploadPanelProps {
  vacancyId: string;
  onUploadSuccess?: () => void;
  disabled?: boolean;
}

export function UploadPanel({ vacancyId, onUploadSuccess, disabled = false }: UploadPanelProps) {
  const [selectedFiles, setSelectedFiles] = useState<FileList | null>(null);
  const [uploading, setUploading] = useState(false);
  const [receipts, setReceipts] = useState<UploadReceipt[]>([]);
  const [jobStatuses, setJobStatuses] = useState<Record<string, JobRead>>({});
  const [announcement, setAnnouncement] = useState<string>('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const onUploadSuccessRef = useRef(onUploadSuccess);
  useEffect(() => {
    onUploadSuccessRef.current = onUploadSuccess;
  }, [onUploadSuccess]);

  // Poll pending extraction jobs concurrently
  useEffect(() => {
    const pendingJobs = receipts
      .filter((r) => r.status === 'accepted' && r.job_id)
      .map((r) => r.job_id as string)
      .filter((id) => {
        const job = jobStatuses[id];
        return !job || job.status === 'queued' || job.status === 'running';
      });

    if (pendingJobs.length === 0) {
      return;
    }

    const timer = setTimeout(async () => {
      try {
        const results = await Promise.allSettled(
          pendingJobs.map((id) => request<JobRead>(`/jobs/${id}`))
        );
        const updates: Record<string, JobRead> = {};
        results.forEach((res, idx) => {
          if (res.status === 'fulfilled') {
            const job = res.value;
            const jobId = pendingJobs[idx];
            updates[jobId] = job;
            if (job.status === 'succeeded') {
              setAnnouncement(`Extraction completed for candidate job ${jobId.slice(0, 8)}.`);
              try {
                onUploadSuccessRef.current?.();
              } catch {
                // Ignore errors from external callback
              }
            } else if (job.status === 'failed' || job.status === 'cancelled') {
              setAnnouncement(`Extraction ${job.status} for candidate job ${jobId.slice(0, 8)}.`);
            }
          }
        });
        if (Object.keys(updates).length > 0) {
          setJobStatuses((prev) => ({ ...prev, ...updates }));
        } else {
          // Retry on next interval if all requests had transient errors
          setJobStatuses((prev) => ({ ...prev }));
        }
      } catch {
        setJobStatuses((prev) => ({ ...prev }));
      }
    }, 1500);

    return () => clearTimeout(timer);
  }, [receipts, jobStatuses]);

  const handleUpload = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedFiles || selectedFiles.length === 0) {
      return;
    }

    setUploading(true);
    setErrorMessage(null);
    setAnnouncement(`Uploading ${selectedFiles.length} file(s)...`);

    const formData = new FormData();
    for (let i = 0; i < selectedFiles.length; i++) {
      formData.append('files', selectedFiles[i]);
    }

    try {
      const batch = await request<UploadBatch>(`/vacancies/${vacancyId}/uploads`, {
        method: 'POST',
        body: formData,
      });

      // Maintain ordered receipts
      const sortedReceipts = [...batch.receipts].sort((a, b) => a.ordinal - b.ordinal);
      setReceipts(sortedReceipts);

      const acceptedCount = sortedReceipts.filter((r) => r.status === 'accepted').length;
      const rejectedCount = sortedReceipts.filter((r) => r.status === 'rejected').length;

      setAnnouncement(
        `Upload complete: ${acceptedCount} accepted, ${rejectedCount} rejected. Processing extraction jobs...`
      );

      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      setSelectedFiles(null);
      onUploadSuccess?.();
    } catch (err: unknown) {
      const msg = err instanceof ApiError ? err.message : 'Upload failed. Please check file format and size.';
      setErrorMessage(msg);
      setAnnouncement(`Upload error: ${msg}`);
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="grid gap-4" aria-label="CV Upload Panel">
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {announcement}
      </div>

      <form onSubmit={handleUpload} className="flex flex-wrap items-center gap-3">
        <label htmlFor="cv-upload-input" className="sr-only">
          CV files
        </label>
        <input
          id="cv-upload-input"
          ref={fileInputRef}
          aria-label="CV files"
          type="file"
          multiple
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          disabled={uploading || disabled}
          onChange={(e) => setSelectedFiles(e.target.files)}
          className="text-xs file:mr-3 file:rounded-md file:border file:border-[#dce2d9] file:bg-white file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-[#435245] hover:file:bg-[#f4f7f4] focus:outline-none"
        />
        <Button
          type="submit"
          disabled={uploading || disabled || !selectedFiles || selectedFiles.length === 0}
        >
          {uploading ? 'Uploading…' : 'Upload CVs'}
        </Button>
      </form>

      {errorMessage && (
        <p role="alert" className="text-xs text-[#9e4b3e]">
          {errorMessage}
        </p>
      )}

      {receipts.length > 0 && (
        <div className="grid gap-2 border-t border-[#e9ede5] pt-3">
          <h3 className="text-xs font-semibold text-[#6e7f71]">Upload Receipts</h3>
          <ul className="grid gap-2" aria-label="Upload receipts list">
            {receipts.map((receipt) => {
              const job = receipt.job_id ? jobStatuses[receipt.job_id] : null;
              const isAccepted = receipt.status === 'accepted';
              return (
                <li
                  key={receipt.ordinal}
                  className="flex flex-wrap items-center justify-between gap-3 rounded border border-[#e9ede5] bg-white p-2.5 text-xs"
                >
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[10px] text-[#6e7f71]">#{receipt.ordinal}</span>
                    <span className="font-medium text-[#2d3a30]">{receipt.filename}</span>
                  </div>

                  <div className="flex items-center gap-3">
                    {isAccepted ? (
                      <>
                        <span className="rounded bg-[#e8f3ec] px-2 py-0.5 text-[11px] font-medium text-[#245346]">
                          Accepted
                        </span>
                        {job && (
                          <span
                            className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                              job.status === 'succeeded'
                                ? 'bg-[#e8f3ec] text-[#245346]'
                                : job.status === 'failed' || job.status === 'cancelled'
                                ? 'bg-[#fdf4ee] text-[#9e4b3e]'
                                : 'bg-[#f4f7f4] text-[#6e7f71]'
                            }`}
                          >
                            Extract: {job.status}
                          </span>
                        )}
                        {receipt.candidate_id && (
                          <div className="flex items-center gap-2">
                            <Link
                              href={`/candidates/${receipt.candidate_id}?vacancy_id=${vacancyId}`}
                              className="font-medium text-[#245346] underline underline-offset-2 hover:text-[#183930]"
                            >
                              Review profile
                            </Link>
                            <Link
                              href={`/candidates/${receipt.candidate_id}`}
                              className="font-medium text-[#245346] underline underline-offset-2 hover:text-[#183930]"
                            >
                              View candidate
                            </Link>
                          </div>
                        )}
                      </>
                    ) : (
                      <>
                        <span className="rounded bg-[#fdf4ee] px-2 py-0.5 text-[11px] font-medium text-[#9e4b3e]">
                          Rejected
                        </span>
                        {receipt.error && <span className="text-[#9e4b3e]">{receipt.error}</span>}
                      </>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
