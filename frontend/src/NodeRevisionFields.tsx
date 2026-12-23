import { useEffect, useState } from 'react';
import { LoaderCircle, RotateCw } from 'lucide-react';
import { listNodeRevisions, loadNodeDefinition, type NodeDefinitionSummary } from './nodeLibrary';
import { useUIPreferences } from './uiPreferences';

type Props = {
  definitionId?: string;
  sourceRevisionId?: string;
  currentRevisionId: string;
  detached: boolean;
  disabled: boolean;
  onAdopt: (revisionId: string) => Promise<string[]>;
};

export function NodeRevisionFields({ definitionId, sourceRevisionId, currentRevisionId, detached, disabled, onAdopt }: Props) {
  const { locale, tr } = useUIPreferences();
  const [revisions, setRevisions] = useState<NodeDefinitionSummary[]>([]);
  const [selected, setSelected] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    const revisions = definitionId
      ? listNodeRevisions(definitionId)
      : sourceRevisionId
        ? loadNodeDefinition(sourceRevisionId).then(source => listNodeRevisions(source.definition_id))
        : Promise.reject(new Error(tr('Revisione sorgente non disponibile.', 'Source revision is unavailable.')));
    revisions
      .then(items => {
        if (!active) return;
        setRevisions(items);
        setSelected(items[0]?.id ?? currentRevisionId);
      })
      .catch(cause => {
        if (active) setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => { active = false; };
  }, [definitionId, sourceRevisionId, currentRevisionId]);

  async function adopt() {
    if (!selected || (selected === currentRevisionId && !detached)) return;
    setBusy(true);
    setError('');
    try {
      const problems = await onAdopt(selected);
      if (problems.length) setError(problems.join('\n'));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="node-revision-card">
      <small>
        {detached
          ? tr('Bozza scollegata da:', 'Draft detached from:')
          : tr('Revisione in uso:', 'Revision in use:')} {currentRevisionId.slice(0, 12)}
      </small>
      <label>
        {tr('Revisione disponibile', 'Available revision')}
        <select
          aria-label={tr('Revisione disponibile', 'Available revision')}
          disabled={disabled || busy || revisions.length < 2}
          value={selected}
          onChange={event => setSelected(event.target.value)}
        >
          {revisions.map(item => (
            <option key={item.id} value={item.id}>
              {item.id === currentRevisionId ? tr('In uso · ', 'In use · ') : ''}
              {new Date(item.created_at).toLocaleString(locale === 'it' ? 'it-IT' : 'en-US')}
              {' · '}{item.id.slice(0, 8)}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        className="secondary-button"
        disabled={disabled || busy || !selected || (selected === currentRevisionId && !detached)}
        onClick={() => void adopt()}
      >
        {busy ? <LoaderCircle size={14} className="spin" /> : <RotateCw size={14} />}
        {tr('Adotta revisione', 'Adopt revision')}
      </button>
      {error && <pre className="studio-field-error" role="alert">{error}</pre>}
    </div>
  );
}
