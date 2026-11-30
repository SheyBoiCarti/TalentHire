'use client';

import { useEffect, useRef, useSyncExternalStore } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import type { components } from '@api-types';
import { AiProviderForm } from '@/components/ai-provider-form';
import { EmbeddingStatus } from '@/components/embedding-status';
import { Button } from '@/components/ui/button';
import { WorkspacePage } from '@/components/workspace-page';
import { WorkspaceStatus } from '@/components/workspace-ui';
import { request } from '@/lib/api';

type SettingsRead = components['schemas']['SettingsRead'];
type HealthRead = components['schemas']['HealthRead'];
type WorkerHealthRead = components['schemas']['WorkerHealthRead'];

const settingsSections = [
  { id: 'language-model', label: 'Language model' },
  { id: 'embedding-model', label: 'Embedding model' },
  { id: 'system-health', label: 'System health' },
];

function subscribeHash(onChange: () => void) {
  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

export default function SettingsPage() {
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => request<SettingsRead>('/settings'),
  });
  const health = useQuery({
    queryKey: ['health'],
    queryFn: () => request<HealthRead>('/health'),
  });
  const workerHealth = useQuery({
    queryKey: ['worker-health'],
    queryFn: () => request<WorkerHealthRead>('/health/worker'),
  });

  const activeSection = useSyncExternalStore(subscribeHash, () => window.location.hash.slice(1), () => '') || 'language-model';
  const hasSyncedHash = useRef(false);
  useEffect(() => {
    if (hasSyncedHash.current || !settings.data) return;
    const hash = window.location.hash.slice(1);
    if (!hash) return;
    hasSyncedHash.current = true;
    const target = document.getElementById(hash);
    if (target) {
      requestAnimationFrame(() => target.scrollIntoView({ block: 'start' }));
    }
  }, [settings.data]);

  const healthChecking = health.isFetching || (!health.data && !health.isError);
  const healthError = health.isError && !health.isFetching;

  return (
    <WorkspacePage section="AI settings">
      <header className="page-header">
        <div>
          <h1>AI settings</h1>
          <p className="mt-1 text-[13px] text-secondary">
            Configure the language and embedding models used by the local workspace.
          </p>
        </div>
      </header>

      <div className="settings-layout">
        <nav aria-label="Settings sections" className="settings-nav">
          {settingsSections.map(({ id, label }) => (
            <a key={id} href={`#${id}`} aria-current={activeSection === id ? 'location' : undefined}>{label}</a>
          ))}
        </nav>

        <div className="section-stack">
            {settings.isPending && (
              <p role="status" className="workspace-section text-secondary">Loading AI settings…</p>
            )}

            {settings.isError && (
              <div className="workspace-section action-row">
                <p role="alert" className="feedback feedback-error">Settings are unavailable.</p>
                <Button variant="outline" onClick={() => settings.refetch()} disabled={settings.isFetching}>
                  Retry settings
                </Button>
              </div>
            )}

            {(['llm', 'embedding'] as const).map((capability) => {
              const state = settings.data?.[capability];
              const heading = capability === 'llm' ? 'Language model' : 'Embedding model';
              const sectionId = capability === 'llm' ? 'language-model' : 'embedding-model';
              const headingId = `${capability}-settings-heading`;
              return (
                <section
                  key={capability}
                  id={sectionId}
                  className="scroll-mt-20"
                  aria-labelledby={headingId}
                >
                  <div className="section-header">
                    <h2 id={headingId}>{heading}</h2>
                    {state && <WorkspaceStatus tone={state.ready ? 'good' : undefined}>{state.ready ? 'Configured' : 'Not configured'}</WorkspaceStatus>}
                  </div>
                  <div className="workspace-card workspace-section grid gap-4">
                    <p className="text-secondary">
                      {capability === 'llm'
                        ? 'Extract structured information from CVs and suggest evaluation criteria.'
                        : 'Create vector representations of approved CV evidence for matching.'}
                    </p>
                    {state ? (
                      <>
                        <AiProviderForm capability={capability} state={state} />
                        <details className="metadata border-t border-border pt-2">
                          <summary className="font-medium text-primary">Configuration details</summary>
                          {state.config && (
                            <div className="workspace-kv">
                              <span>Active · revision {state.revision}</span>
                              <span>{state.config.provider} · {state.config.model} · {state.has_key ? 'key stored' : 'no key stored'}</span>
                            </div>
                          )}
                          <p>
                            {capability === 'llm'
                              ? 'Test connection sends a fixed synthetic phrase to verify reachability and credentials. Full CV extraction uses a separate schema and output limits.'
                              : 'Test connection sends a fixed synthetic phrase to the selected destination.'}
                          </p>
                        </details>
                        {capability === 'embedding' && state.ready && <EmbeddingStatus />}
                      </>
                    ) : (
                      <p className="metadata">
                        {settings.isError ? 'Provider configuration is currently unavailable.' : 'Loading provider configuration…'}
                      </p>
                    )}
                  </div>
                </section>
              );
            })}

          <section
            id="system-health"
            className="scroll-mt-20"
            aria-labelledby="system-health-heading"
          >
            <h2 id="system-health-heading" className="section-header">System health</h2>
            <div className="workspace-card workspace-section">
              <div className="workspace-kv">
                <span>Database</span>
                <p
                  role="status"
                  aria-label="Database status"
                  className={`inline-flex items-center gap-1.5 text-xs ${
                    healthError
                      ? 'font-medium text-danger'
                      : healthChecking
                        ? 'font-medium text-secondary'
                        : 'font-medium text-foreground'
                  }`}
                >
                  {healthError ? (
                    <AlertTriangle className="size-4 shrink-0" strokeWidth={1.65} aria-hidden="true" />
                  ) : !healthChecking && health.data ? (
                    <CheckCircle2 className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                  ) : null}
                  <span>
                    {healthChecking
                      ? 'Checking connection…'
                      : healthError
                        ? 'Connection unavailable'
                        : 'Database connected'}
                  </span>
                </p>
              </div>

              {healthError && (
                <p role="alert" className="feedback feedback-error">
                  Database health check failed. Verify the local service and retry.
                </p>
              )}

              {([['Language model', settings.data?.llm], ['Embedding model', settings.data?.embedding]] as const).map(([label, state]) => (
                <div className="workspace-kv" key={label}>
                  <span>{label}</span>
                  <WorkspaceStatus tone={state?.ready ? 'good' : undefined}>
                    {state ? state.ready ? 'Configured' : 'Setup required' : settings.isPending ? 'Checking…' : 'Unavailable'}
                  </WorkspaceStatus>
                </div>
              ))}

              <div className="workspace-kv">
                <div>
                  <p className="text-[13px] font-medium text-foreground">Background worker</p>
                  <p className="metadata mt-0.5">
                    {workerHealth.data?.last_seen_at
                      ? `Last heartbeat: ${new Date(workerHealth.data.last_seen_at).toLocaleString()}`
                      : 'No worker heartbeat recorded yet.'}
                  </p>
                </div>
                <p
                  role="status"
                  aria-label="Background worker status"
                  className={`inline-flex items-center gap-1.5 text-xs ${
                    workerHealth.isError || workerHealth.data?.worker === 'unavailable'
                      ? 'font-medium text-danger'
                      : workerHealth.isFetching || !workerHealth.data
                        ? 'font-medium text-secondary'
                        : 'font-medium text-foreground'
                  }`}
                >
                  {workerHealth.data?.worker === 'unavailable' ? (
                    <AlertTriangle className="size-4 shrink-0" strokeWidth={1.65} aria-hidden="true" />
                  ) : workerHealth.data?.worker === 'ready' ? (
                    <CheckCircle2 className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
                  ) : null}
                  <span>
                    {workerHealth.isFetching || (!workerHealth.data && !workerHealth.isError)
                      ? 'Checking worker…'
                      : workerHealth.isError
                        ? 'Worker status unavailable'
                        : workerHealth.data?.worker === 'ready'
                          ? 'Worker active'
                          : 'Worker unavailable'}
                  </span>
                </p>
              </div>

              {workerHealth.data?.worker === 'unavailable' && (
                <p role="status" aria-label="Background worker notice" className="feedback feedback-warning">
                  Background processing is paused while the worker is offline
                  {workerHealth.data.queued_jobs > 0
                    ? ` (${workerHealth.data.queued_jobs} queued ${workerHealth.data.queued_jobs === 1 ? 'job' : 'jobs'} waiting)`
                    : ''}
                  . Queued work is retained and will complete automatically once the worker restarts.
                </p>
              )}

              <div className="action-row mt-3">
                <Button
                  variant="outline"
                  onClick={() => {
                    void health.refetch();
                    void workerHealth.refetch();
                  }}
                  disabled={health.isFetching || workerHealth.isFetching}
                >
                  <CheckCircle2 className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
                  Check connection
                </Button>
              </div>
            </div>
          </section>
        </div>
      </div>
    </WorkspacePage>
  );
}
