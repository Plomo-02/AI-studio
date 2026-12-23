import { useState } from 'react';
import { FlaskConical, LoaderCircle } from 'lucide-react';
import { api } from './api';
import { useUIPreferences } from './uiPreferences';

type PythonParams = Record<string, unknown>;
type Props = { value: PythonParams; onChange: (key: string, value: unknown) => void; disabled: boolean };

export function PythonNodeFields({ value, onChange, disabled }: Props) {
  const { tr } = useUIPreferences();
  const [args, setArgs] = useState('{}');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState('');
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [draftErrors, setDraftErrors] = useState<Record<string, string>>({});

  async function probe() {
    setBusy(true);
    setResult('');
    try {
      const body = await api.post<{ result: unknown; duration_ms: number }>(
        '/api/tools/python/graph-test',
        { parameters: value, args: JSON.parse(args) },
      );
      setResult(JSON.stringify(body.result, null, 2));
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
      <small>{tr('Python viene eseguito localmente in un processo isolato. Abilita l’esecuzione locale per provare gli script.', 'Python runs locally in an isolated process. Enable local execution to run scripts.')}</small>
      <label>
        {tr('Script Python · def run(args, context)', 'Python script · def run(args, context)')}
        <textarea
          aria-label={tr('Script Python', 'Python script')}
          rows={10}
          spellCheck={false}
          disabled={disabled}
          value={String(value.code ?? '')}
          onChange={event => onChange('code', event.target.value)}
        />
      </label>
      {jsonField('bindings', tr('Associazioni argomenti · JSON', 'Argument bindings · JSON'), {}, 5)}
      <small>{tr('Lascia {} se lo script non richiede ingressi collegati, oppure mappa una porta (es. {"question": {"port": "query", "path": "effective"}}).', 'Leave {} if the script needs no connected inputs, or map an input port (e.g. {"question": {"port": "query", "path": "effective"}}).')}</small>
      {jsonField('output_schema', tr('Schema JSON di uscita', 'Output JSON Schema'), { type: 'object' }, 5)}
      <label>
        {tr('Percorso di uscita', 'Output path')}
        <input
          aria-label={tr('Percorso di uscita', 'Output path')}
          disabled={disabled}
          value={String(value.output_path ?? '')}
          placeholder={tr('Vuoto per restituire l’intero valore', 'Leave empty to return the full value')}
          onChange={event => onChange('output_path', event.target.value)}
        />
      </label>
      <label>
        {tr('Argomenti di prova · JSON', 'Test arguments · JSON')}
        <textarea aria-label={tr('Argomenti di prova', 'Test arguments')} rows={3} spellCheck={false} disabled={disabled || busy} value={args} onChange={event => setArgs(event.target.value)} />
      </label>
      <button type="button" className="secondary-button" disabled={disabled || busy || Object.values(draftErrors).some(Boolean)} onClick={() => void probe()}>
        {busy ? <LoaderCircle size={14} className="spin" /> : <FlaskConical size={14} />}
        {tr('Prova', 'Test')}
      </button>
      {result && <pre role="status" className="python-node-result">{result}</pre>}
    </div>
  );
}
