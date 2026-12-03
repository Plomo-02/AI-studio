import { useState } from 'react';
import { Check, Database, Settings2, Zap } from 'lucide-react';
import type { WorkspaceSection } from './navigation';
import { detectLocalOllama } from './ollamaDetect';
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

  if (!status) return null;

  const missingIndexOnLanding = !hasIndex && !['documents', 'settings', 'knowledge'].includes(section);
  const missingProvider = !status.llm_configured && section !== 'settings';

  if (!missingIndexOnLanding && !missingProvider && !notice) {
    return null;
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

  const title = !hasIndex
    ? tr('Workspace vuoto: nessun documento indicizzato.', 'Empty workspace: no indexed documents yet.')
    : tr('Provider AI da configurare per esecuzione e sintesi.', 'AI Provider not yet configured for generation.');

  const body = !hasIndex
    ? section === 'graphs'
      ? tr(
          'Puoi disegnare e salvare bozze di Flowgraph ora. Carica documenti o rileva Ollama locale su 127.0.0.1:11434 per eseguire le pipeline.',
          'You can design and save Flowgraph drafts now. Upload documents or detect local Ollama on 127.0.0.1:11434 to run pipelines.',
        )
      : tr(
          'Carica e indicizza i tuoi documenti oppure rileva Ollama locale su 127.0.0.1:11434 per iniziare.',
          'Upload and index your documents or detect local Ollama on 127.0.0.1:11434 to get started.',
        )
    : tr(
        'Collega Ollama locale su 127.0.0.1:11434 in 1 clic oppure apri Impostazioni per aggiungere un Provider AI.',
        'Connect local Ollama on 127.0.0.1:11434 in 1 click or open Settings to configure an AI Provider.',
      );

  return (
    <section
      className={`panel workspace-onboarding ${section === 'graphs' ? 'compact' : ''}`}
      aria-label={tr('Avvio rapido workspace', 'Workspace quick setup')}
    >
      <div>
        <strong>{title}</strong>
        <p>{body}</p>
        {notice && (
          <p className="setup-success" role="status" style={{ marginTop: 8, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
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
            <Database size={15} />
            {tr('Apri Documenti & Ingestion', 'Open Documents & Ingestion')}
          </button>
        )}
        <button
          type="button"
          className="secondary-button"
          disabled={detectingOllama}
          onClick={() => void handleDetectOllama()}
        >
          <Zap size={15} />
          {detectingOllama
            ? tr('Rilevamento Ollama…', 'Detecting Ollama…')
            : tr('Rileva Ollama locale (127.0.0.1:11434)', 'Detect local Ollama (127.0.0.1:11434)')}
        </button>
        <button
          type="button"
          className="secondary-button"
          onClick={() => onNavigate('settings')}
        >
          <Settings2 size={15} />
          {tr('Apri Impostazioni', 'Open Settings')}
        </button>
      </div>
    </section>
  );
}
