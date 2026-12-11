import { useState } from 'react';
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

  async function save() {
    setBusy(true);
    setError('');
    try {
      onSaved(await saveNodeDefinition(name, nodeType, parameters, sourceRevisionId));
      setName('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return <details className="node-library-panel">
    <summary>{tr('Salva in libreria', 'Save to library')}</summary>
    <form onSubmit={event => { event.preventDefault(); void save(); }}>
      <label>
        {tr('Nome della definizione', 'Definition name')}
        <input value={name} maxLength={80} disabled={disabled || busy} onChange={event => setName(event.target.value)} />
      </label>
      <button type="submit" disabled={disabled || busy || !name.trim()}>{tr('Crea revisione', 'Save revision')}</button>
      {error && <p role="alert">{error}</p>}
    </form>
  </details>;
}
