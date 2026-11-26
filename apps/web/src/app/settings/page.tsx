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
    <div>

      <section className="page-header">
        <h1>Language and embedding models</h1>
        <p className="text-secondary">Configure each capability separately. Every hosted request destination needs its own explicit consent, and nothing is required for manual vacancy work.</p>
      </section>
      {settings.isError && (
        <section className="workspace-card" aria-labelledby="settings-error">
          <div className="status-layout">
            <div>
              <h2 id="settings-error">Settings are unavailable.</h2>
              <p>The local services did not answer. Offline startup still supports manual vacancy features.</p>
              <Button variant="outline" onClick={() => settings.refetch()} disabled={settings.isFetching}>Retry</Button>
            </div>
          </div>
        </section>
      )}
      {settings.data && (
        <section className="grid gap-8 pb-20">
          {(['llm', 'embedding'] as const).map((capability) => (
            <div key={capability} className="workspace-card">
              <div className="card-heading">
                <span className="section-index">{capability === 'llm' ? '01 / LANGUAGE MODEL' : '02 / EMBEDDING MODEL'}</span>
                <span className="phase-label">
                  {settings.data[capability].ready ? `Active · revision ${settings.data[capability].revision}` : 'Not configured'}
                </span>
              </div>
              <div className="status-layout">
                <AiProviderForm capability={capability} state={settings.data[capability]} />
                <div className="connection-panel">
                  <span className="connection-label">CURRENT CONFIGURATION</span>
                  <p className="connection-detail" role="status">
                    {settings.data[capability].config
                      ? `${settings.data[capability].config?.provider} · ${settings.data[capability].config?.model}${settings.data[capability].has_key ? ' · key stored' : ' · no key stored'}`
                      : 'No provider is configured for this capability yet.'}
                  </p>
                  <p className="privacy-note">Keys never appear in responses or exports. A connection check sends only a fixed synthetic phrase, never your documents.</p>
                  {capability === 'embedding' && settings.data.embedding.ready && (
                    <div className="mt-4">
                      <EmbeddingStatus />
                    </div>
                  )}
                </div>
              </div>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
