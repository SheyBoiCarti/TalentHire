'use client';

import { useQuery } from '@tanstack/react-query';
import type { components } from '@api-types';
import { AiProviderForm } from '@/components/ai-provider-form';
import { EmbeddingStatus } from '@/components/embedding-status';
import { Button } from '@/components/ui/button';
import { request } from '@/lib/api';

type SettingsRead = components['schemas']['SettingsRead'];

export default function SettingsPage() {
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => request<SettingsRead>('/settings'),
  });
  return (
    <>
      <header className="page-header"><h1>AI settings</h1></header>
      {settings.isPending && <p role="status" className="feedback">Loading AI settings…</p>}
      {settings.isError && (
        <div className="action-row mb-4">
          <p role="alert" className="feedback feedback-error">Settings are unavailable.</p>
          <Button variant="outline" onClick={() => settings.refetch()} disabled={settings.isFetching}>Retry settings</Button>
        </div>
      )}
      {settings.data && (
        <div className="workspace-card divide-y divide-border">
          {(['llm', 'embedding'] as const).map((capability) => {
            const state = settings.data[capability];
            const heading = capability === 'llm' ? 'Language model' : 'Embedding model';
            const headingId = `${capability}-settings-heading`;
            return (
              <section key={capability} className="workspace-section grid gap-3" aria-labelledby={headingId}>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <h2 id={headingId}>{heading}</h2>
                  <span role="status" className={`badge ${state.ready ? 'bg-success-soft text-success' : 'bg-muted text-secondary'}`}>
                    {state.ready ? `Active · revision ${state.revision}` : 'Not configured'}
                  </span>
                  {state.config && (
                    <p className="metadata">{state.config.provider} · {state.config.model} · {state.has_key ? 'key stored' : 'no key stored'}</p>
                  )}
                </div>
                <div className="settings-split">
                  <AiProviderForm capability={capability} state={state} />
                  <div className="grid content-start gap-3">
                    <p className="metadata">Test connection sends a fixed synthetic phrase to the selected destination.</p>
                    {capability === 'embedding' && state.ready && <EmbeddingStatus />}
                  </div>
                </div>
              </section>
            );
          })}
        </div>
      )}
    </>
  );
}
