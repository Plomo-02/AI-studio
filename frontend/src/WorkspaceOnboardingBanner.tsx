import { useState } from 'react';
import { Check, Database, Settings2, X, Zap } from 'lucide-react';
import type { WorkspaceSection } from './navigation';
import { detectLocalOllama, detectLocalVllm } from './ollamaDetect';
import { invalidateProviderCache } from './ProviderOverrideField';
import {
  dismissOnboarding,
  isOnboardingDismissed,
  resolveOnboardingReason,
  type OnboardingReason,
} from './onboardingBanner';
import type { Status } from './types';
import { useUIPreferences } from './uiPreferences';

/** First-run onboarding banner for missing index or unconfigured AI provider, with 1-click local Ollama/vLLM setup. */
export function WorkspaceOnboardingBanner({
  section,
  status,
  hasIndex,
  onNavigate,
  onDetected,
  onError,
}: {
  section: WorkspaceSection;
  status: Status | null;
  hasIndex: boolean;
  onNavigate: (section: WorkspaceSection) => void;
  onDetected: () => Promise<void>;
  onError: (err: unknown) => void;
}) {
  const { locale, tr } = useUIPreferences();
  const [detecting, setDetecting] = useState<'ollama' | 'vllm' | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [dismissedReason, setDismissedReason] = useState<OnboardingReason | null>(null);

  if (!status) return null;

  const reason = resolveOnboardingReason({
    section,
    hasIndex,
    llmConfigured: status.llm_configured,
  });

  if (!reason && !notice) {
    return null;
  }

  if (reason && !notice && (dismissedReason === reason || isOnboardingDismissed(reason))) {
    return null;
  }

  function handleDismiss() {
    if (reason) {
      dismissOnboarding(reason);
      setDismissedReason(reason);
    }
    setNotice(null);
  }

  async function handleDetect(kind: 'ollama' | 'vllm') {
    setDetecting(kind);
    setNotice(null);
    try {
      const res = kind === 'ollama' ? await detectLocalOllama(locale) : await detectLocalVllm(locale);
      invalidateProviderCache();
      await onDetected();
      const missingEmb = res.missing_embedding_model
        ? tr(
            ' Nessun modello embedding rilevato: esegui es. `ollama pull nomic-embed-text` per la ricerca semantica locale.',
            ' No embedding model detected: pull one (e.g. `ollama pull nomic-embed-text`) for local semantic search.',
          )
        : '';
      setNotice(
        kind === 'ollama'
          ? tr(
              `Ollama locale rilevato su 127.0.0.1:11434 (${res.models_count} modelli).${missingEmb}`,
              `Local Ollama detected on 127.0.0.1:11434 (${res.models_count} models).${missingEmb}`,
            )
          : tr(
              `vLLM locale rilevato su ${res.base_url ?? 'locale'} (${res.models_count} modelli).${missingEmb}`,
              `Local vLLM detected at ${res.base_url ?? 'local'} (${res.models_count} models).${missingEmb}`,
            ),
      );
    } catch (err) {
      onError(err);
    } finally {
      setDetecting(null);
    }
  }

  const compact = section === 'graphs';
  const showProviderActions = !status.llm_configured;

  const title = !hasIndex
    ? tr('Workspace vuoto: nessun documento indicizzato.', 'Empty workspace: no indexed documents yet.')
    : tr('Provider AI da configurare per esecuzione e sintesi.', 'AI Provider not yet configured for generation.');

  const body = !hasIndex
    ? showProviderActions
      ? compact
        ? tr(
            'Puoi disegnare bozze ora; carica documenti o rileva Ollama/vLLM per eseguire.',
            'Draft pipelines now; upload docs or detect Ollama/vLLM to run.',
          )
        : tr(
            'Carica e indicizza i tuoi documenti oppure rileva Ollama/vLLM locale per iniziare.',
            'Upload and index your documents or detect local Ollama/vLLM to get started.',
          )
      : compact
        ? tr('Carica documenti per eseguire la pipeline.', 'Upload documents to run pipelines.')
        : tr(
            'Carica e indicizza i tuoi documenti nella sezione Documenti & Ingestion per iniziare.',
            'Upload and index your documents in Documents & Ingestion to get started.',
          )
    : compact
      ? tr(
          'Collega Ollama o vLLM locale in 1 clic o apri Impostazioni.',
          'Connect local Ollama or vLLM in 1 click or open Settings.',
        )
      : tr(
          'Collega Ollama o vLLM locale in 1 clic oppure apri Impostazioni per aggiungere un Provider AI.',
          'Connect local Ollama or vLLM in 1 click or open Settings to configure an AI Provider.',
        );

  return (
    <section
      className={`panel workspace-onboarding ${compact ? 'compact' : ''}`}
      aria-label={tr('Avvio rapido workspace', 'Workspace quick setup')}
    >
      <div className="workspace-onboarding-copy">
        <strong>{title}</strong>
        {!(compact && notice) && <p>{body}</p>}
        {notice && (
          <p className="setup-success workspace-onboarding-notice" role="status">
            <Check size={14} />
            {notice}
          </p>
        )}
      </div>
      <div className="workspace-onboarding-actions">
        {!hasIndex && section !== 'documents' && (
          <button
            type="button"
            className="primary-button"
            onClick={() => onNavigate('documents')}
          >
            <Database size={14} />
            {compact ? tr('Documenti', 'Documents') : tr('Apri Documenti & Ingestion', 'Open Documents & Ingestion')}
          </button>
        )}
        {showProviderActions && (
          <>
            <button
              type="button"
              className="secondary-button"
              disabled={detecting !== null}
              onClick={() => void handleDetect('ollama')}
            >
              <Zap size={14} />
              {detecting === 'ollama'
                ? tr('Rilevamento…', 'Detecting…')
                : compact
                  ? tr('Rileva Ollama', 'Detect Ollama')
                  : tr('Rileva Ollama locale', 'Detect local Ollama')}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={detecting !== null}
              onClick={() => void handleDetect('vllm')}
            >
              <Zap size={14} />
              {detecting === 'vllm'
                ? tr('Rilevamento…', 'Detecting…')
                : compact
                  ? tr('Rileva vLLM', 'Detect vLLM')
                  : tr('Rileva vLLM locale', 'Detect local vLLM')}
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => onNavigate('settings')}
            >
              <Settings2 size={14} />
              {compact ? tr('Impostazioni', 'Settings') : tr('Apri Impostazioni', 'Open Settings')}
            </button>
          </>
        )}
        <button
          type="button"
          className="studio-icon-button workspace-onboarding-dismiss"
          aria-label={tr('Chiudi avviso avvio rapido', 'Dismiss quick setup banner')}
          title={tr('Chiudi avviso', 'Dismiss')}
          onClick={handleDismiss}
        >
          <X size={15} />
        </button>
      </div>
    </section>
  );
}
