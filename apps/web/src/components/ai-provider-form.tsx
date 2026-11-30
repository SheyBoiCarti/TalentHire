'use client';
import { useRef, useState } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Shield } from 'lucide-react';
import type { components } from '@api-types';
import { Button } from '@/components/ui/button';
import { ApiError, request } from '@/lib/api';
import { ReindexConfirmationModal } from '@/components/embedding-status';
import { WorkspaceDialog, WorkspaceDialogFooter, WorkspaceDialogHeader } from '@/components/workspace-dialog';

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

const MODEL_PLACEHOLDERS: Record<string, { llm: string; embedding: string }> = {
  openai: { llm: 'e.g. gpt-4o-mini', embedding: 'e.g. text-embedding-3-small' },
  openrouter: { llm: 'e.g. openai/gpt-4o-mini', embedding: 'e.g. text-embedding-3-small' },
  anthropic: { llm: 'e.g. claude-3-5-sonnet-latest', embedding: 'e.g. text-embedding-3-small' },
  gemini: { llm: 'e.g. gemini-2.5-flash', embedding: 'e.g. text-embedding-004' },
  nvidia: { llm: 'e.g. meta/llama-3.1-8b-instruct', embedding: 'e.g. nvidia/nemotron-embed-8b' },
  ollama: { llm: 'e.g. llama3.1:8b', embedding: 'e.g. nomic-embed-text' },
  mock: { llm: 'synthetic-v1', embedding: 'synthetic-v1' },
  custom: { llm: 'e.g. meta/llama-3.1-8b-instruct', embedding: 'e.g. text-embedding-3-small' },
};

const inputClass = 'field';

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
  const [consentError, setConsentError] = useState<string | null>(null);
  const [confirmModalCount, setConfirmModalCount] = useState<number | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const consentInputRef = useRef<HTMLInputElement>(null);
  const [prevRevision, setPrevRevision] = useState(state.revision);
  if (state.revision !== prevRevision) {
    setPrevRevision(state.revision);
    setProvider(state.config?.provider ?? 'openai');
    setModel(state.config?.model ?? '');
    setBaseUrl(state.config?.base_url ?? '');
    setHosted(state.config?.hosted ?? true);
    setConsent(state.config?.destination_consent ?? false);
    setApiKey('');
    setConsentError(null);
    setConfirmModalCount(null);
  }
  const destination = providerDestination(provider, baseUrl);
  const canReuseKey = state.has_key && provider === state.config?.provider &&
    hosted === state.config.hosted &&
    destination === providerDestination(provider, state.config.base_url ?? '');

  function resetDestination() {
    setConsent(false);
    setApiKey('');
    setConfirmModalCount(null);
    setConsentError(null);
    setMessages(null);
  }

  function validateHostedConsent(): boolean {
    if (!hosted) {
      setConsentError(null);
      return true;
    }
    if (destination === '') {
      const text = 'Enter a Base URL for this hosted provider before testing or saving.';
      setConsentError(text);
      setMessages({ kind: 'error', text });
      return false;
    }
    if (!consent) {
      const text = `Check "I consent to sending this capability's prompts to that destination" to allow requests to ${destination}.`;
      setConsentError(text);
      setMessages({ kind: 'error', text });
      consentInputRef.current?.focus();
      return false;
    }
    setConsentError(null);
    return true;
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
    onMutate: () => setMessages(null),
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
    onMutate: () => setMessages(null),
    onSuccess: (result) =>
      setMessages(
        result.ok
          ? {
              kind: 'ok',
              text:
                capability === 'llm'
                  ? 'Connection check passed. Basic connectivity and minimal JSON verified; full CV extraction is verified when processing CVs.'
                  : `Connection check passed${result.dimension ? ` (dimension ${result.dimension})` : ''}.`,
            }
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
    onMutate: () => setMessages(null),
    onSuccess: (updated) => {
      setConfirmClear(false);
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
      setConfirmClear(false);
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
  const modelInputId = `${capability}-model-input`;
  const consentErrorId = `${capability}-consent-error`;
  const modelPlaceholder = (MODEL_PLACEHOLDERS[provider] ?? MODEL_PLACEHOLDERS.custom)[capability];

  return (
    <form
      className="grid min-w-0 gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!busy && validateHostedConsent()) save.mutate(false);
      }}
      aria-label={`${label} settings`}
    >
      <div className="grid gap-[6px]">
        <label className="field-label" htmlFor={`${capability}-provider`}>Provider</label>
        <select id={`${capability}-provider`} className={inputClass} value={provider} disabled={busy} onChange={(e) => {
          const next = e.target.value;
          resetDestination();
          setProvider(next);
          setBaseUrl('');
          setHosted(next !== 'mock' && next !== 'ollama');
          if (next === 'mock') setModel('synthetic-v1');
          else if (provider === 'mock') setModel('');
        }}>
          {state.supported_providers.map((name) => <option key={name} value={name}>{name === 'mock' ? 'Mock (offline demo)' : name}</option>)}
        </select>
        <label className="field-label mt-2" htmlFor={modelInputId}>Model</label>
        <input id={modelInputId} className={inputClass} disabled={busy} value={model} maxLength={256} onChange={(e) => setModel(e.target.value)} placeholder={modelPlaceholder} required />
        {['custom', 'ollama'].includes(provider) && (
          <>
            <label className="field-label" htmlFor={`${capability}-base-url`}>Base URL</label>
            <input id={`${capability}-base-url`} className={inputClass} value={baseUrl} maxLength={2048} disabled={busy} onChange={(e) => {
              if (providerDestination(provider, e.target.value) !== destination) resetDestination();
              setBaseUrl(e.target.value);
            }} placeholder={provider === 'ollama' ? 'http://localhost:11434/v1' : 'https://your-local-endpoint/v1'} />
          </>
        )}
      </div>
      <div className="grid gap-[6px]">
        <label hidden={provider === 'mock'} className="check-label" htmlFor={`${capability}-hosted`}>
          <input id={`${capability}-hosted`} type="checkbox" checked={hosted} disabled={busy || provider === 'mock'} onChange={(e) => { setHosted(e.target.checked); resetDestination(); }} /> Hosted provider (data leaves this machine)
        </label>
        {hosted && (
          <div className="grid gap-2 border-l-2 border-control bg-muted p-3">
            <p className="metadata flex items-start gap-2">
              <Shield className="mt-0.5 size-4 shrink-0 text-icon" strokeWidth={1.65} aria-hidden="true" />
              <span>
                {destination === ''
                  ? 'Choose a base URL for this hosted provider.'
                  : `Requests for this capability go to ${destination}. Confirm below to allow it.`}
              </span>
            </p>
            <label className="check-label" htmlFor={`${capability}-consent`}>
              <input
                ref={consentInputRef}
                id={`${capability}-consent`}
                type="checkbox"
                disabled={busy}
                checked={consent}
                aria-invalid={consentError ? 'true' : undefined}
                aria-describedby={consentError ? consentErrorId : undefined}
                onChange={(e) => {
                  setConsent(e.target.checked);
                  if (e.target.checked) {
                    setConsentError(null);
                    setMessages(null);
                  }
                }}
              />{' '}
              I consent to sending this capability&apos;s prompts to that destination
            </label>
            {consentError && (
              <p id={consentErrorId} className="text-xs font-medium text-danger">
                {consentError}
              </p>
            )}
          </div>
        )}
        <label className="field-label" htmlFor={`${capability}-api-key`}>API key</label>
        <input id={`${capability}-api-key`} type="password" className={inputClass} value={apiKey} autoComplete="off" disabled={busy || provider === 'mock'} onChange={(e) => setApiKey(e.target.value)} placeholder={provider === 'mock' ? 'Not configured' : canReuseKey ? 'Stored for this destination' : 'Enter a key if required'} />
        {provider !== 'mock' && <p className="metadata">Keys are stored on this machine only.</p>}
      </div>
      <div className="action-row">
        <Button type="button" variant="outline" disabled={busy} onClick={() => { if (validateHostedConsent()) test.mutate(); }}>
          <CheckCircle2 className="size-4 text-icon" strokeWidth={1.65} aria-hidden="true" />
          {test.isPending ? 'Testing…' : 'Test connection'}
        </Button>
        <Button type="submit" disabled={busy}>{save.isPending ? 'Saving…' : 'Save and activate'}</Button>
        {(state.ready || state.has_key) && (
          <Button type="button" variant="ghost" className="text-danger" disabled={busy} onClick={() => setConfirmClear(true)}>
            Clear configuration
          </Button>
        )}
      </div>
      {busy && <p role="status" className="metadata">
        {test.isPending ? 'Testing connection…' : save.isPending ? 'Saving configuration…' : 'Clearing configuration…'}
      </p>}
      {messages && (
        <div className="action-row">
          <p role={messages.kind === 'ok' ? 'status' : 'alert'} className={`feedback ${messages.kind === 'ok' ? 'feedback-success' : 'feedback-error'}`}>
            {messages.text}
          </p>
          {messages.kind === 'conflict' && <Button type="button" variant="outline" onClick={() => location.reload()}>Reload</Button>}
        </div>
      )}
      {confirmModalCount !== null && (
        <ReindexConfirmationModal
          affectedCount={confirmModalCount}
          onConfirm={() => save.mutate(true)}
          onCancel={() => setConfirmModalCount(null)}
          isPending={save.isPending}
        />
      )}
      {confirmClear && (
        <WorkspaceDialog
          label="Clear configuration?"
          size="max-w-md"
          dismissible={!clearConfiguration.isPending}
          onClose={() => setConfirmClear(false)}
        >
          <WorkspaceDialogHeader title="Clear configuration?" disabled={clearConfiguration.isPending} />
          <div className="px-[22px] py-5">
            <Dialog.Description className="text-sm text-secondary">
              Clear the {label.toLowerCase()} configuration and its stored key?
            </Dialog.Description>
          </div>
          <WorkspaceDialogFooter>
            <Dialog.Close render={<Button type="button" variant="outline" disabled={clearConfiguration.isPending} />}>
              Cancel
            </Dialog.Close>
            <Button
              type="button"
              variant="destructive"
              disabled={clearConfiguration.isPending}
              onClick={() => clearConfiguration.mutate()}
            >
              {clearConfiguration.isPending ? 'Clearing…' : 'Confirm clear'}
            </Button>
          </WorkspaceDialogFooter>
        </WorkspaceDialog>
      )}
    </form>
  );
}
