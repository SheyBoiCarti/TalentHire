'use client';
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';
import { ReindexConfirmationModal } from '@/components/embedding-status';

type CapabilitySettings = components['schemas']['CapabilitySettings'];
type ProbeResult = components['schemas']['ProbeResult'];
type SettingsRead = components['schemas']['SettingsRead'];

/** Hosted preset destinations mirror the server's fixed endpoint policy. */
const PRESET_DESTINATIONS: Record<string, string> = {
  openai: 'https://api.openai.com/v1',
  openrouter: 'https://openrouter.ai/api/v1',
  anthropic: 'https://api.anthropic.com',
  gemini: 'https://generativelanguage.googleapis.com',
  nvidia: 'https://integrate.api.nvidia.com/v1',
  ollama: 'http://localhost:11434',
};

const inputClass = 'w-full rounded-md border border-[#dce2d9] bg-white px-3 py-2 text-sm outline-none focus:border-[#53816e]';

function providerDestination(provider: string, baseUrl: string): string {
  return (baseUrl.trim() || PRESET_DESTINATIONS[provider] || '').replace(/\/+$/, '');
}

export function AiProviderForm({ capability, state }: { capability: 'llm' | 'embedding'; state: CapabilitySettings }) {
  const queryClient = useQueryClient();
  const [provider, setProvider] = useState(state.config?.provider ?? 'openai');
  const [model, setModel] = useState(state.config?.model ?? '');
  const [baseUrl, setBaseUrl] = useState(state.config?.base_url ?? '');
  const [hosted, setHosted] = useState(state.config?.hosted ?? true);
  const [consent, setConsent] = useState(state.config?.destination_consent ?? false);
  const [apiKey, setApiKey] = useState('');
  const [messages, setMessages] = useState<{ kind: 'ok' | 'error' | 'conflict'; text: string } | null>(null);
  const [confirmModalCount, setConfirmModalCount] = useState<number | null>(null);
  const destination = providerDestination(provider, baseUrl);
  const canReuseKey = state.has_key && provider === state.config?.provider &&
    hosted === state.config.hosted &&
    destination === providerDestination(provider, state.config.base_url ?? '');

  function resetDestination() {
    setConsent(false);
    setApiKey('');
    setConfirmModalCount(null);
    setMessages(null);
  }

  const body = (confirmReindex?: boolean) => ({
    provider,
    model,
    base_url: baseUrl.trim() || null,
    hosted,
    destination_consent: hosted && consent,
    hosted_consent_destination: hosted && consent && destination !== '' ? destination : null,
    ...(confirmReindex !== undefined ? { confirm_reindex: confirmReindex } : {}),
    ...(apiKey === '' ? {} : { api_key: apiKey }),
  });

  const conflict = (error: unknown) =>
    error instanceof ApiError && error.code === 'stale_revision';

  const save = useMutation({
    mutationFn: async (confirmReindex: boolean = false) =>
      request<SettingsRead>(`/settings/${capability}`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ ...body(confirmReindex), expected_revision: state.revision }),
      }),
    onSuccess: () => {
      setApiKey('');
      setConfirmModalCount(null);
      void queryClient.invalidateQueries({ queryKey: ['settings'] });
      void queryClient.invalidateQueries({ queryKey: ['reindex-status'] });
      void queryClient.invalidateQueries({ queryKey: ['applications'] });
      setMessages({ kind: 'ok', text: 'Settings saved and active.' });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'reindex_confirmation_required') {
        const count = typeof error.details?.affected_count === 'number' ? error.details.affected_count : 1;
        setConfirmModalCount(count);
        return;
      }
      setApiKey('');
      setConfirmModalCount(null);
      if (conflict(error)) setMessages({ kind: 'conflict', text: 'Settings changed elsewhere. Reload to see the current version, then retry.' });
      else if (error instanceof ApiError) setMessages({ kind: 'error', text: error.message });
      else setMessages({ kind: 'error', text: 'Saving failed. Try again.' });
    },
  });

  const test = useMutation({
    mutationFn: async () =>
      request<ProbeResult>(`/settings/${capability}/test`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body()),
      }),
    onSuccess: (result) =>
      setMessages(
        result.ok
          ? { kind: 'ok', text: `Connection check passed${result.dimension ? ` (dimension ${result.dimension})` : ''}.` }
          : { kind: 'error', text: `Connection check failed: ${result.safe_error ?? 'unavailable'}.` },
      ),
    onError: (error) =>
      setMessages(
        error instanceof ApiError
          ? { kind: 'error', text: error.message }
          : { kind: 'error', text: 'The connection check could not run.' },
      ),
  });

  const clearConfiguration = useMutation({
    mutationFn: async () =>
      request<SettingsRead>(`/settings/${capability}`, {
        method: 'DELETE',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ expected_revision: state.revision }),
      }),
    onSuccess: (updated) => {
      const configured = updated[capability].config;
      setProvider(configured?.provider ?? 'openai');
      setModel(configured?.model ?? '');
      setBaseUrl(configured?.base_url ?? '');
      setHosted(configured?.hosted ?? true);
      resetDestination();
      queryClient.setQueryData(['settings'], updated);
      void queryClient.invalidateQueries({ queryKey: ['reindex-status'] });
      void queryClient.invalidateQueries({ queryKey: ['applications'] });
      setMessages({ kind: 'ok', text: 'Configuration cleared.' });
    },
    onError: (error) => {
      setApiKey('');
      setMessages(
        conflict(error)
          ? { kind: 'conflict', text: 'Settings changed elsewhere. Reload to continue.' }
          : { kind: 'error', text: error instanceof ApiError ? error.message : 'Clearing failed.' },
      );
    },
  });

  const busy = save.isPending || test.isPending || clearConfiguration.isPending;
  const label = capability === 'llm' ? 'Language model' : 'Embedding model';

  return (
    <form
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!busy) save.mutate(false);
      }}
      aria-label={`${label} settings`}
    >
      <div className="grid gap-2">
        <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`${capability}-provider`}>Provider</label>
        <select id={`${capability}-provider`} className={inputClass} value={provider} disabled={busy} onChange={(e) => {
          const next = e.target.value;
          resetDestination();
          setProvider(next);
          setBaseUrl('');
          setHosted(next !== 'mock' && next !== 'ollama');
          if (next === 'mock') setModel('synthetic-v1');
          else if (provider === 'mock') setModel('');
        }}>
          {state.supported_providers.map((name) => <option key={name} value={name}>{name === 'mock' ? 'Mock' : name}</option>)}
        </select>
        <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`${capability}-model`}>Model</label>
        <input id={`${capability}-model`} className={inputClass} value={model} maxLength={256} onChange={(e) => setModel(e.target.value)} placeholder={capability === 'llm' ? 'e.g. meta/llama-3.1-8b-instruct' : 'e.g. nvidia/nemotron-embed-8b'} required />
        {['custom', 'ollama'].includes(provider) && (
          <>
            <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`${capability}-base-url`}>Base URL</label>
            <input id={`${capability}-base-url`} className={inputClass} value={baseUrl} maxLength={2048} disabled={busy} onChange={(e) => {
              if (providerDestination(provider, e.target.value) !== destination) resetDestination();
              setBaseUrl(e.target.value);
            }} placeholder={provider === 'ollama' ? 'http://localhost:11434/v1' : 'https://your-local-endpoint/v1'} />
          </>
        )}
      </div>
      <div className="grid gap-2 text-sm">
        <label className="flex items-center gap-2" htmlFor={`${capability}-hosted`}>
          <input id={`${capability}-hosted`} type="checkbox" checked={hosted} disabled={busy || provider === 'mock'} onChange={(e) => { setHosted(e.target.checked); resetDestination(); }} /> Hosted provider (data leaves this machine)
        </label>
        {hosted && (
          <div className="grid gap-2 rounded-md border border-[#e4e9df] bg-[#fbfbf8] p-3">
            <p className="text-xs leading-5 text-[#68746a]">
              {destination === ''
                ? 'Choose a base URL for this hosted provider.'
                : `Requests for this capability go to ${destination}. Confirm below to allow it.`}
            </p>
            <label className="flex items-center gap-2" htmlFor={`${capability}-consent`}>
              <input id={`${capability}-consent`} type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} /> I consent to sending this capability&apos;s prompts to that destination
            </label>
          </div>
        )}
        <label className="text-xs font-semibold text-[#6e7f71]" htmlFor={`${capability}-api-key`}>API key</label>
        <input id={`${capability}-api-key`} type="password" className={inputClass} value={apiKey} autoComplete="off" disabled={busy || provider === 'mock'} onChange={(e) => setApiKey(e.target.value)} placeholder={canReuseKey ? 'Stored for this destination' : 'Enter a key if required'} />
        <p className="text-xs text-[#68746a]">Keys are stored on this machine only and are never shown again.</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="outline" disabled={busy} onClick={() => test.mutate()}>Test connection</Button>
        <Button type="submit" disabled={busy}>Save and activate</Button>
        {(state.ready || state.has_key) && (
          <Button type="button" variant="outline" disabled={busy} onClick={() => {
            if (window.confirm(`Clear the ${label.toLowerCase()} configuration and its stored key?`)) clearConfiguration.mutate();
          }}>Clear configuration</Button>
        )}
      </div>
      {messages && (
        <p role={messages.kind === 'ok' ? 'status' : 'alert'} className={messages.kind === 'ok' ? 'text-sm text-[#345b43]' : 'text-sm text-[#9e4b3e]'}>
          {messages.text}
          {messages.kind === 'conflict' && <button type="button" className="ml-2 underline" onClick={() => location.reload()}>Reload</button>}
        </p>
      )}
      {confirmModalCount !== null && (
        <ReindexConfirmationModal
          affectedCount={confirmModalCount}
          onConfirm={() => save.mutate(true)}
          onCancel={() => setConfirmModalCount(null)}
          isPending={save.isPending}
        />
      )}
    </form>
  );
}
