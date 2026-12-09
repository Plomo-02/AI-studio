import { useState } from 'react';
import { Check, Database, Settings2, X, Zap } from 'lucide-react';
import type { WorkspaceSection } from './navigation';
import { detectLocalOllama } from './ollamaDetect';
import {
  dismissOnboarding,
  isOnboardingDismissed,
  resolveOnboardingReason,
  type OnboardingReason,
} from './onboardingBanner';
import type { Status } from './types';
import { useUIPreferences } from './uiPreferences';

/** First-run onboarding banner for missing index or unconfigured AI provider, with 1-click local Ollama setup. */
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
  const [detectingOllama, setDetectingOllama] = useState(false);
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

  async function handleDetectOllama() {
    setDetectingOllama(true);
    setNotice(null);
    try {
      const res = await detectLocalOllama(locale);
      await onDetected();
      setNotice(
        tr(
          `Ollama locale rilevato su 127.0.0.1:11434 (${res.models_count} modelli) e impostato nei ruoli predefiniti.`,
          `Local Ollama detected on 127.0.0.1:11434 (${res.models_count} models) and assigned to default roles.`,
        ),
      );
    } catch (err) {
      onError(err);
    } finally {
      setDetectingOllama(false);
    }
  }

  const compact = section === 'graphs';

  const title = !hasIndex
    ? tr('Workspace vuoto: nessun documento indicizzato.', 'Empty workspace: no indexed documents yet.')
    : tr('Provider AI da configurare per esecuzione e sintesi.', 'AI Provider not yet configured for generation.');

  const body = !hasIndex
    ? compact
      ? tr(
          'Puoi disegnare bozze ora; carica documenti o rileva Ollama per eseguire.',
          'Draft pipelines now; upload docs or detect Ollama to run.',
        )
      : tr(
          'Carica e indicizza i tuoi documenti oppure rileva Ollama locale su 127.0.0.1:11434 per iniziare.',
          'Upload and index your documents or detect local Ollama on 127.0.0.1:11434 to get started.',
        )
    : compact
      ? tr(
          'Collega Ollama locale in 1 clic o apri Impostazioni.',
          'Connect local Ollama in 1 click or open Settings.',
        )
      : tr(
          'Collega Ollama locale su 127.0.0.1:11434 in 1 clic oppure apri Impostazioni per aggiungere un Provider AI.',
          'Connect local Ollama on 127.0.0.1:11434 in 1 click or open Settings to configure an AI Provider.',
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
        <button
          type="button"
          className="secondary-button"
          disabled={detectingOllama}
          onClick={() => void handleDetectOllama()}
        >
          <Zap size={14} />
          {detectingOllama
            ? tr('Rilevamento…', 'Detecting…')
            : compact
              ? tr('Rileva Ollama', 'Detect Ollama')
              : tr('Rileva Ollama locale (127.0.0.1:11434)', 'Detect local Ollama (127.0.0.1:11434)')}
        </button>
        <button
          type="button"
          className="secondary-button"
          onClick={() => onNavigate('settings')}
        >
          <Settings2 size={14} />
          {compact ? tr('Impostazioni', 'Settings') : tr('Apri Impostazioni', 'Open Settings')}
        </button>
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
