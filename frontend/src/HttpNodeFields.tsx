import { useEffect, useState } from 'react';
import { FlaskConical, LoaderCircle } from 'lucide-react';
import { api } from './api';
import { useUIPreferences } from './uiPreferences';

type EndpointSummary = { id: string; name: string; has_token: boolean; input_schema: Record<string, unknown> };
type Props = {
  value: Record<string, unknown>;
  libraryRevisionId?: string;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
};

export function HttpNodeFields({ value, libraryRevisionId, onChange, disabled }: Props) {
  const { tr } = useUIPreferences();
  const [endpoints, setEndpoints] = useState<EndpointSummary[]>([]);
  const [loadError, setLoadError] = useState('');
  const [args, setArgs] = useState('{}');
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [draftErrors, setDraftErrors] = useState<Record<string, string>>({});
  const [result, setResult] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    api.get<EndpointSummary[]>('/api/tools/endpoints')
      .then(items => { if (active) setEndpoints(items); })
      .catch(error => { if (active) setLoadError(error instanceof Error ? error.message : String(error)); });
    return () => { active = false; };
  }, []);

  const selected = endpoints.find(endpoint => endpoint.id === value.endpoint_id);

  async function probe() {
    if (!selected) return;
    setBusy(true);
    setResult('');
    try {
      const response = await api.post<{ result: unknown }>(
        `/api/tools/endpoints/${selected.id}/graph-test`,
        {
          arguments: JSON.parse(args),
          output_schema: value.output_schema,
          output_path: value.output_path,
          ...(libraryRevisionId ? { library_revision_id: libraryRevisionId } : {}),
        },
      );
      setResult(JSON.stringify(response.result, null, 2));
    } catch (error) {
      setResult(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  function jsonField(key: string, label: string, fallback: unknown, rows: number) {
    const text = drafts[key] ?? JSON.stringify(value[key] ?? fallback, null, 2);
    return (
      <label>
        {label}
        <textarea
          aria-label={label}
          rows={rows}
          spellCheck={false}
          disabled={disabled}
          value={text}
          onChange={event => {
            const draft = event.target.value;
            setDrafts(current => ({ ...current, [key]: draft }));
            try {
              const parsed = JSON.parse(draft);
              onChange(key, parsed);
              if (key === 'bindings' && parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                const keys = Object.keys(parsed as Record<string, unknown>);
                if (keys.length > 0 && JSON.stringify(value[key] ?? {}) !== JSON.stringify(parsed)) {
                  setDraftErrors(current => ({
                    ...current,
                    [key]: tr(
                      'Collega prima le porte indicate sul canvas affinché il binding sia valido.',
                      'Connect the referenced input ports on the canvas first so this binding can be saved.',
                    ),
                  }));
                  return;
                }
              }
              setDraftErrors(current => ({ ...current, [key]: '' }));
            } catch (error) {
              setDraftErrors(current => ({ ...current, [key]: error instanceof Error ? error.message : 'Invalid JSON' }));
            }
          }}
        />
        {draftErrors[key] && <small className="studio-field-error" role="alert">{draftErrors[key]}</small>}
      </label>
    );
  }

  return (
    <div className="studio-parameter-fields">
      <label>
        {tr('Endpoint POST salvato', 'Saved POST endpoint')}
        <select
          aria-label={tr('Endpoint HTTP del nodo', 'HTTP node endpoint')}
          disabled={disabled || !endpoints.length}
          value={String(value.endpoint_id ?? '')}
          onChange={event => {
            onChange('endpoint_id', event.target.value || null);
            onChange('endpoint_manifest', null);
          }}
        >
          <option value="">{tr('Seleziona un endpoint…', 'Select an endpoint…')}</option>
          {endpoints.map(endpoint => <option key={endpoint.id} value={endpoint.id}>{endpoint.name}{endpoint.has_token ? ' · token' : ''}</option>)}
        </select>
      </label>
      {loadError && <p role="alert">{loadError}</p>}
      {!endpoints.length && !loadError && <small>{tr('Crea prima un endpoint nella scheda Strumenti.', 'Create an endpoint first in the Tools tab.')}</small>}
      {selected && <small>{tr('Schema argomenti registrato:', 'Registered argument schema:')} <code>{JSON.stringify(selected.input_schema)}</code></small>}
      {jsonField('bindings', tr('Associazioni argomenti · JSON', 'Argument bindings · JSON'), {}, 5)}
      {jsonField('output_schema', tr('Schema JSON di uscita', 'Output JSON Schema'), { type: 'object' }, 5)}
      <label>
        {tr('Percorso di uscita', 'Output path')}
        <input
          aria-label={tr('Percorso di uscita', 'Output path')}
          disabled={disabled}
          value={String(value.output_path ?? '')}
          onChange={event => onChange('output_path', event.target.value)}
          placeholder={tr('Vuoto per restituire l’intero valore', 'Leave empty to return the full value')}
        />
      </label>
      <label>
        {tr('Argomenti di prova · JSON', 'Test arguments · JSON')}
        <textarea aria-label={tr('Argomenti di prova', 'Test arguments')} rows={3} spellCheck={false} disabled={disabled || busy} value={args} onChange={event => setArgs(event.target.value)} />
      </label>
      <button type="button" className="secondary-button" disabled={disabled || busy || !selected || Object.values(draftErrors).some(Boolean)} onClick={() => void probe()}>
        {busy ? <LoaderCircle size={14} className="spin" /> : <FlaskConical size={14} />}
        {tr('Prova', 'Test')}
      </button>
      {result && <pre role="status" className="python-node-result">{result}</pre>}
    </div>
  );
}
