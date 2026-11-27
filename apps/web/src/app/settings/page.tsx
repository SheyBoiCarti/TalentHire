'use client';

import { useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Database, ListChecks, Sparkles } from 'lucide-react';
import type { components } from '@api-types';
import { AiProviderForm } from '@/components/ai-provider-form';
import { EmbeddingStatus } from '@/components/embedding-status';
import { Button } from '@/components/ui/button';
import { WorkspacePage } from '@/components/workspace-page';
import { request } from '@/lib/api';

type SettingsRead = components['schemas']['SettingsRead'];
type HealthRead = components['schemas']['HealthRead'];

export default function SettingsPage() {
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => request<SettingsRead>('/settings'),
  });
  const health = useQuery({
    queryKey: ['health'],
    queryFn: () => request<HealthRead>('/health'),
  });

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
            Configure how TalentHire extracts evidence, indexes profiles, and connects locally.
          </p>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[185px_minmax(0,1fr)] lg:items-start">
        <nav aria-label="Settings sections" className="flex flex-wrap gap-1 lg:sticky lg:top-[68px] lg:flex-col">
          <a
            href="#language-model"
            className="inline-flex min-h-9 items-center gap-2 rounded px-2.5 py-1.5 text-[13px] font-medium text-secondary transition-colors hover:bg-hover hover:text-foreground max-md:min-h-11"
          >
            <Sparkles className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
            <span>Language model</span>
          </a>
          <a
            href="#embedding-model"
            className="inline-flex min-h-9 items-center gap-2 rounded px-2.5 py-1.5 text-[13px] font-medium text-secondary transition-colors hover:bg-hover hover:text-foreground max-md:min-h-11"
          >
            <ListChecks className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
            <span>Embedding model</span>
          </a>
          <a
            href="#system-health"
            className="inline-flex min-h-9 items-center gap-2 rounded px-2.5 py-1.5 text-[13px] font-medium text-secondary transition-colors hover:bg-hover hover:text-foreground max-md:min-h-11"
          >
            <Database className="size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
            <span>System health</span>
          </a>
        </nav>

        <div className="grid min-w-0 max-w-[900px] gap-6">
          <div className="workspace-card divide-y divide-border">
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
                  className="workspace-section scroll-mt-20 grid gap-4"
                  aria-labelledby={headingId}
                >
                  <div className="border-b border-border pb-3">
                    <h2 id={headingId}>{heading}</h2>
                    <p className="metadata mt-0.5">
                      {capability === 'llm'
                        ? 'Generate criteria suggestions and assess CV evidence.'
                        : 'Index approved candidate profiles for semantic retrieval.'}
                    </p>
                  </div>

                  {state ? (
                    <div className="settings-split">
                      <AiProviderForm capability={capability} state={state} />
                      <div className="grid content-start gap-3">
                        <div className="grid gap-1 border-b border-border pb-3">
                          <span role="status" className={`text-xs ${state.ready ? 'font-semibold text-foreground' : 'text-secondary'}`}>
                            {state.ready ? `Active · revision ${state.revision}` : 'Not configured'}
                          </span>
                          {state.config && (
                            <p className="metadata">
                              {state.config.provider} · {state.config.model} · {state.has_key ? 'key stored' : 'no key stored'}
                            </p>
                          )}
                        </div>
                        <p className="metadata">Test connection sends a fixed synthetic phrase to the selected destination.</p>
                        {capability === 'embedding' && state.ready && <EmbeddingStatus />}
                      </div>
                    </div>
                  ) : (
                    <p className="metadata">
                      {settings.isError ? 'Provider configuration is currently unavailable.' : 'Loading provider configuration…'}
                    </p>
                  )}
                </section>
              );
            })}
          </div>

          <section
            id="system-health"
            className="workspace-card workspace-section scroll-mt-20 grid gap-3"
            aria-labelledby="system-health-heading"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
              <div>
                <h2 id="system-health-heading">System health</h2>
                <p className="metadata mt-0.5">Local database connectivity and readiness.</p>
              </div>
              <p
                role="status"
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

            <div className="action-row">
              <Button variant="outline" onClick={() => health.refetch()} disabled={health.isFetching}>
                <CheckCircle2 className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
                Check connection
              </Button>
            </div>
          </section>
        </div>
      </div>
    </WorkspacePage>
  );
}
