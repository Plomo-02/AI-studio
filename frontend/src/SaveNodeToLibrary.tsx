import { useState } from 'react';
import { BookmarkPlus, Check, LoaderCircle } from 'lucide-react';
import { saveNodeDefinition, type SavedNodeDefinition } from './nodeLibrary';
import { useUIPreferences } from './uiPreferences';

export function SaveNodeToLibrary({
  nodeType,
  parameters,
  sourceRevisionId,
  disabled,
  onSaved,
}: {
  nodeType: string;
  parameters: Record<string, unknown>;
  sourceRevisionId?: string;
  disabled: boolean;
  onSaved: (definition: SavedNodeDefinition) => void;
}) {
  const { tr } = useUIPreferences();
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [savedName, setSavedName] = useState('');

  async function save() {
    const trimmed = name.trim();
    if (!trimmed) return;
    setBusy(true);
    setError('');
    setSavedName('');
    try {
      const saved = await saveNodeDefinition(trimmed, nodeType, parameters, sourceRevisionId);
      onSaved(saved);
      setName('');
      setSavedName(saved.name || trimmed);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="node-library-panel">
      <summary>
        <BookmarkPlus size={14} />
        <span>{tr('Salva in libreria', 'Save to library')}</span>
      </summary>
      <form
        className="node-library-form"
        onSubmit={event => {
          event.preventDefault();
          void save();
        }}
      >
        <small className="node-library-panel-hint">
          {tr(
            'Salva questo nodo come revisione riutilizzabile nella Libreria nodi a sinistra.',
            'Save this node as a reusable revision in the left Node Library.',
          )}
        </small>
        <label>
          {tr('Nome della definizione', 'Definition name')}
          <input
            value={name}
            maxLength={80}
            placeholder={tr('es. Agente Ricerca', 'e.g. Research Agent')}
            disabled={disabled || busy}
            onChange={event => {
              setName(event.target.value);
              if (savedName) setSavedName('');
            }}
          />
        </label>
        <div className="node-library-form-actions">
          <button
            type="submit"
            className="primary-button studio-compact-btn"
            disabled={disabled || busy || !name.trim()}
          >
            {busy && <LoaderCircle size={13} className="spin" />}
            <span>{tr('Crea revisione', 'Save revision')}</span>
          </button>
        </div>
        {savedName && (
          <p className="node-library-saved-notice" role="status">
            <Check size={13} />
            <span>
              {tr(
                `Salvato "${savedName}" in Nodi salvati.`,
                `Saved "${savedName}" under Saved nodes.`,
              )}
            </span>
          </p>
        )}
        {error && (
          <p className="studio-field-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </details>
  );
}
