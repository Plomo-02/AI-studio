import { useEffect, useMemo, useState } from 'react';
import { Code2, LoaderCircle, Pencil, Play, Plus, RefreshCw, Save, Trash2, X } from 'lucide-react';
import { api } from './api';
import { SearchablePicker, type PickerItem } from './SearchablePicker';
import { starterArgsFromSchema } from './toolHelpers';
import { useUIPreferences } from './uiPreferences';

export type PythonTool = {
  id: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  code: string;
  timeout_seconds: number;
  max_output_bytes: number;
};

const DEFAULT_SCHEMA = {
  type: 'object',
  properties: {
    query: { type: 'string' },
  },
  additionalProperties: false,
};

const DEFAULT_CODE = `def run(args: dict, context: dict):
    return {"result": args}`;

export function PythonToolsPanel({
  disabled,
  onRegistryChange,
  allowLocalExecution = false,
}: {
  disabled: boolean;
  onRegistryChange?: () => void;
  allowLocalExecution?: boolean;
}) {
  const { tr } = useUIPreferences();
  const [tools, setTools] = useState<PythonTool[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // CRUD form state
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [schemaText, setSchemaText] = useState(JSON.stringify(DEFAULT_SCHEMA, null, 2));
  const [code, setCode] = useState(DEFAULT_CODE);
  const [timeoutSeconds, setTimeoutSeconds] = useState(10);
  const [maxOutputBytes, setMaxOutputBytes] = useState(65536);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  // "Testa script" drawer state
  const [testArgsText, setTestArgsText] = useState('{}');
  const [testBusy, setTestBusy] = useState(false);
  const [testResult, setTestResult] = useState<string>('');
  const [testStdout, setTestStdout] = useState<string>('');
  const [testError, setTestError] = useState<string>('');
  const [testDurationMs, setTestDurationMs] = useState<number | null>(null);

  const selected = useMemo(
    () => tools.find(item => item.id === selectedId) ?? null,
    [tools, selectedId],
  );

  async function reload(selectAfter?: string) {
    const rows = await api<PythonTool[]>('/api/tools/python');
    setTools(rows);
    if (selectAfter) {
      setSelectedId(selectAfter);
    } else if (selectedId && !rows.some(r => r.id === selectedId)) {
      setSelectedId(rows[0]?.id ?? null);
    } else if (!selectedId && rows.length > 0) {
      setSelectedId(rows[0].id);
    }
    return rows;
  }

  useEffect(() => {
    let active = true;
    api<PythonTool[]>('/api/tools/python')
      .then(rows => {
        if (!active) return;
        setTools(rows);
        if (rows.length > 0) {
          setSelectedId(rows[0].id);
          setTestArgsText(starterArgsFromSchema(rows[0].input_schema));
        }
      })
      .catch(e => {
        if (active) setError(e instanceof Error ? e.message : tr('Errore caricamento script Python', 'Failed to load Python scripts'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setTestResult('');
    setTestStdout('');
    setTestError('');
    setTestDurationMs(null);
    setConfirmDeleteId(null);
    if (selected) {
      setTestArgsText(starterArgsFromSchema(selected.input_schema));
    }
  }, [selectedId]);

  function openForm(tool?: PythonTool) {
    setError('');
    setNotice('');
    setEditingId(tool?.id ?? null);
    setName(tool?.name ?? '');
    setDescription(tool?.description ?? '');
    setSchemaText(JSON.stringify(tool?.input_schema ?? DEFAULT_SCHEMA, null, 2));
    setCode(tool?.code ?? DEFAULT_CODE);
    setTimeoutSeconds(tool?.timeout_seconds ?? 10);
    setMaxOutputBytes(tool?.max_output_bytes ?? 65536);
    setFormOpen(true);
  }

  async function save() {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const input_schema = JSON.parse(schemaText) as Record<string, unknown>;
      const payload = {
        name: name.trim(),
        description: description.trim(),
        input_schema,
        code,
        timeout_seconds: timeoutSeconds,
        max_output_bytes: maxOutputBytes,
      };
      const saved = editingId
        ? await api.put<PythonTool>(`/api/tools/python/${editingId}`, payload)
        : await api.post<PythonTool>('/api/tools/python', payload);
      await reload(saved.id);
      setFormOpen(false);
      setEditingId(null);
      setTestArgsText(starterArgsFromSchema(saved.input_schema));
      setNotice(tr(`Script Python «${saved.name}» salvato.`, `Python script «${saved.name}» saved.`));
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Salvataggio script Python non riuscito.', 'Failed to save Python script.'));
    } finally {
      setBusy(false);
    }
  }

  async function remove(tool: PythonTool) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/tools/python/${tool.id}`);
      const remaining = tools.filter(item => item.id !== tool.id);
      setTools(remaining);
      setConfirmDeleteId(null);
      if (selectedId === tool.id) {
        setSelectedId(remaining[0]?.id ?? null);
      }
      if (editingId === tool.id) {
        setFormOpen(false);
        setEditingId(null);
      }
      setNotice(tr(`Script Python «${tool.name}» eliminato.`, `Python script «${tool.name}» deleted.`));
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Eliminazione non riuscita.', 'Deletion failed.'));
    } finally {
      setBusy(false);
    }
  }

  async function runTest() {
    if (!selected) return;
    setTestBusy(true);
    setTestResult('');
    setTestStdout('');
    setTestError('');
    setTestDurationMs(null);
    const t0 = performance.now();
    try {
      const parsedArgs = JSON.parse(testArgsText || '{}') as Record<string, unknown>;
      const res = await api<{ result: unknown; duration_ms: number; stdout?: string }>(
        `/api/tools/python/${selected.id}/test`,
        { args: parsedArgs },
      );
      setTestResult(JSON.stringify(res.result, null, 2));
      setTestStdout(res.stdout ?? '');
      setTestDurationMs(res.duration_ms);
    } catch (e) {
      setTestDurationMs(Math.round(performance.now() - t0));
      setTestError(e instanceof Error ? e.message : tr('Esecuzione test fallita.', 'Test run failed.'));
    } finally {
      setTestBusy(false);
    }
  }

  const pickerItems = useMemo<PickerItem[]>(
    () =>
      tools.map(tool => {
        const props = tool.input_schema?.properties;
        const paramCount =
          props && typeof props === 'object' && !Array.isArray(props) ? Object.keys(props).length : 0;
        return {
          id: tool.id,
          label: tool.name,
          description: tool.description,
          category: paramCount > 0 ? 'parametrized' : 'no_params',
          categoryLabel: paramCount > 0 ? tr('Con parametri', 'With parameters') : tr('Senza parametri', 'No parameters'),
          badge: `Python · ${tool.timeout_seconds}s`,
          badgeTone: 'purple',
          meta: `${paramCount} param · max ${Math.round(tool.max_output_bytes / 1024)} KB`,
          keywords: ['python', tool.name, tool.description],
        };
      }),
    [tools, tr],
  );

  return (
    <div className="integration-settings">
      <div className="setup-subpanel-header">
        <div>
          <h3>{tr('Script Python custom', 'Custom Python scripts')}</h3>
          <p className="muted-text">
            {tr('Strumenti Python isolati (python -I, env ripulito, directory temporanea).', 'Isolated Python tools (python -I, clean env, temp working dir).')}
          </p>
          {allowLocalExecution === false && (
            <p className="muted-text" role="note">
              {tr(
                'Esecuzione locale disabilitata di default sulla piattaforma. Per eseguire o testare script Python custom, avvia il server con RAG_ALLOW_LOCAL_EXECUTION=1.',
                'Local execution is disabled by default. Start the server with RAG_ALLOW_LOCAL_EXECUTION=1 to run or test custom Python scripts.',
              )}
            </p>
          )}
        </div>
        <div className="integration-actions">
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => {
              setError('');
              setNotice('');
              reload().catch(e => setError(e instanceof Error ? e.message : tr('Errore caricamento', 'Loading error')));
            }}
          >
            <RefreshCw size={14} />
            {tr('Aggiorna', 'Refresh')}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => openForm()}
          >
            <Plus size={14} />
            {tr('Nuovo script Python', 'New Python script')}
          </button>
        </div>
      </div>

      {loading ? (
        <small>{tr('Caricamento script Python…', 'Loading Python scripts…')}</small>
      ) : tools.length === 0 ? (
        <div className="endpoint-empty">
          <Code2 size={18} />
          <span>{tr('Nessuno script Python registrato. Crea il primo strumento isolato.', 'No Python scripts registered. Create your first isolated tool.')}</span>
        </div>
      ) : (
        <SearchablePicker
          compact
          items={pickerItems}
          selectedIds={selectedId ? [selectedId] : []}
          disabled={disabled || busy}
          ariaLabel={tr('Script Python custom', 'Custom Python scripts')}
          searchPlaceholder={tr('Cerca script Python per nome o descrizione…', 'Search Python scripts by name or description…')}
          categoryOrder={['parametrized', 'no_params']}
          onSelect={id => setSelectedId(id)}
        />
      )}

      {selected && !formOpen && (
        <div className="endpoint-tool-card enabled">
          <div className="setup-subpanel-header">
            <div>
              <strong>{selected.name}</strong>
              <p>{selected.description}</p>
            </div>
            <div className="integration-actions">
              <span className="tag purple">{selected.timeout_seconds}s timeout</span>
              <span className="tag">{Math.round(selected.max_output_bytes / 1024)} KB max</span>
            </div>
          </div>
          <div className="endpoint-tool-actions">
            <button
              type="button"
              aria-label={tr(`Modifica script ${selected.name}`, `Edit script ${selected.name}`)}
              disabled={disabled || busy}
              onClick={() => openForm(selected)}
            >
              <Pencil size={12} />
              {tr('Modifica', 'Edit')}
            </button>
            {confirmDeleteId !== selected.id && (
              <button
                type="button"
                aria-label={tr(`Elimina script ${selected.name}`, `Delete script ${selected.name}`)}
                disabled={disabled || busy}
                onClick={() => setConfirmDeleteId(selected.id)}
              >
                <Trash2 size={12} />
                {tr('Elimina', 'Delete')}
              </button>
            )}
          </div>
          {confirmDeleteId === selected.id && (
            <div className="integration-confirm" role="group" aria-label={tr(`Conferma eliminazione ${selected.name}`, `Confirm delete ${selected.name}`)}>
              <span>{tr(`Eliminare «${selected.name}»?`, `Delete «${selected.name}»?`)}</span>
              <button
                type="button"
                className="studio-remove"
                disabled={disabled || busy}
                onClick={() => remove(selected)}
              >
                <Trash2 size={14} />
                {tr('Conferma eliminazione', 'Confirm delete')}
              </button>
              <button
                type="button"
                className="text-button"
                disabled={disabled || busy}
                onClick={() => setConfirmDeleteId(null)}
              >
                {tr('Annulla', 'Cancel')}
              </button>
            </div>
          )}

          <details className="endpoint-probe" open>
            <summary>
              <Play size={12} />
              {tr('Testa script', 'Test script')}
            </summary>
            <p>
              {tr('Invia argomenti JSON a def run(args, context) in sottoprocesso isolato.', 'Send JSON arguments to def run(args, context) in an isolated subprocess.')}
            </p>
            <textarea
              aria-label={tr(`Argomenti di prova ${selected.name}`, `Test arguments ${selected.name}`)}
              rows={3}
              spellCheck={false}
              disabled={disabled || testBusy}
              value={testArgsText}
              onChange={e => setTestArgsText(e.target.value)}
            />
            <div className="integration-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={disabled || testBusy || allowLocalExecution === false}
                onClick={runTest}
              >
                {testBusy ? <LoaderCircle size={13} className="spin" /> : <Play size={13} />}
                {tr('Testa script', 'Test script')}
              </button>
              {testDurationMs !== null && (
                <span className="tag" aria-label={tr('Durata test Python', 'Python test duration')}>
                  {testDurationMs} ms
                </span>
              )}
            </div>
            {testError && (
              <p role="alert" className="integration-error">
                {testError}
              </p>
            )}
            {testResult && (
              <pre aria-label={tr(`Risultato test ${selected.name}`, `Test result ${selected.name}`)}>{testResult}</pre>
            )}
            {testStdout && (
              <pre aria-label={`Stdout test ${selected.name}`}>stdout: {testStdout}</pre>
            )}
          </details>
        </div>
      )}

      {formOpen && (
        <div className="endpoint-tool-form">
          <div className="endpoint-tools-heading">
            <h3>{editingId ? tr('Modifica script Python', 'Edit Python script') : tr('Nuovo script Python', 'New Python script')}</h3>
            <button
              type="button"
              aria-label={tr('Annulla modifica script Python', 'Cancel Python script edit')}
              disabled={busy}
              onClick={() => {
                setFormOpen(false);
                setEditingId(null);
              }}
            >
              <X size={15} />
            </button>
          </div>
          <label>
            {tr('Nome identificatore script', 'Script identifier name')}
            <input
              aria-label={tr('Nome identificatore script Python', 'Python script identifier name')}
              placeholder="compute_discount"
              maxLength={64}
              disabled={disabled || busy}
              value={name}
              onChange={e => setName(e.target.value)}
            />
          </label>
          <label>
            {tr('Descrizione per l’agente', 'Description for agent')}
            <textarea
              aria-label={tr('Descrizione script Python', 'Python script description')}
              rows={2}
              maxLength={2000}
              disabled={disabled || busy}
              value={description}
              onChange={e => setDescription(e.target.value)}
            />
          </label>
          <label>
            {tr('Schema parametri · JSON Schema Draft 2020-12', 'Parameter schema · JSON Schema Draft 2020-12')}
            <textarea
              className="endpoint-schema"
              aria-label={tr('Schema parametri script Python', 'Python script parameter schema')}
              rows={7}
              spellCheck={false}
              disabled={disabled || busy}
              value={schemaText}
              onChange={e => setSchemaText(e.target.value)}
            />
          </label>
          <label>
            {tr('Codice Python', 'Python code')} (<code>def run(args: dict, context: dict)</code>)
            <textarea
              className="endpoint-schema"
              aria-label={tr('Codice Python dello script', 'Script Python code')}
              rows={9}
              spellCheck={false}
              disabled={disabled || busy}
              value={code}
              onChange={e => setCode(e.target.value)}
            />
          </label>
          <details className="advanced-drawer">
            <summary>{tr('Opzioni avanzate', 'Advanced options')}</summary>
            <div className="setup-grid">
              <label>
                {tr('Timeout esecuzione (secondi)', 'Execution timeout (seconds)')}
                <input
                  aria-label={tr('Timeout script Python', 'Python script timeout')}
                  type="number"
                  min={1}
                  max={30}
                  disabled={disabled || busy}
                  value={timeoutSeconds}
                  onChange={e => setTimeoutSeconds(Number(e.target.value))}
                />
              </label>
              <label>
                {tr('Limite output (byte, max 256 KB)', 'Output limit (bytes, max 256 KB)')}
                <input
                  aria-label={tr('Limite output script Python', 'Python script output limit')}
                  type="number"
                  min={1024}
                  max={262144}
                  step={1024}
                  disabled={disabled || busy}
                  value={maxOutputBytes}
                  onChange={e => setMaxOutputBytes(Number(e.target.value))}
                />
              </label>
            </div>
          </details>
          <div className="integration-actions">
            <button
              type="button"
              className="primary-button"
              disabled={disabled || busy || !name.trim() || !description.trim() || !code.trim()}
              onClick={save}
            >
              {busy ? <LoaderCircle size={14} className="spin" /> : <Save size={14} />}
              {tr('Salva script Python', 'Save Python script')}
            </button>
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => {
                setFormOpen(false);
                setEditingId(null);
              }}
            >
              {tr('Annulla', 'Cancel')}
            </button>
          </div>
        </div>
      )}

      {notice && (
        <p role="status" className="integration-notice">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="integration-error">
          {error}
        </p>
      )}
    </div>
  );
}
