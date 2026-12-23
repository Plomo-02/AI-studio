import { useEffect, useState } from 'react';
import { Code2, LoaderCircle, Pencil, Play, Plus, Save, Trash2, X } from 'lucide-react';
import { api } from './api';
import { starterArgsFromSchema } from './toolHelpers';
import { useUIPreferences } from './uiPreferences';

type Tool = { id: string; name: string; description: string; url: string; input_schema: Record<string, unknown>; timeout_seconds: number; has_token: boolean };
const sampleSchema = { type: 'object', properties: { a: { type: 'number' }, b: { type: 'number' } }, required: ['a', 'b'], additionalProperties: false };

function ToolProbe({ tool, disabled }: { tool: Tool; disabled: boolean }) {
  const { tr } = useUIPreferences();
  const [argumentsText, setArgumentsText] = useState(() =>
    JSON.stringify(starterArgsFromSchema(tool.input_schema), null, 2),
  );
  const [result, setResult] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true); setResult(''); setError('');
    try { const data = await api<{ result: unknown }>(`/api/tools/endpoints/${tool.id}/test`, { arguments: JSON.parse(argumentsText) }); setResult(JSON.stringify(data.result, null, 2)); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <details className="endpoint-probe"><summary><Play size={12}/>{tr('Prova endpoint', 'Test endpoint')}</summary><p>{tr('Invia questi parametri al tool salvato.', 'Send these parameters to the saved tool.')}</p><textarea aria-label={tr(`Parametri di prova ${tool.name}`, `Test parameters ${tool.name}`)} rows={3} value={argumentsText} disabled={disabled || busy} onChange={e => setArgumentsText(e.target.value)}/><button className="secondary-button" disabled={disabled || busy} onClick={run}>{busy ? <LoaderCircle size={13} className="spin"/> : <Play size={13}/>}{tr(`Esegui prova ${tool.name}`, `Run test ${tool.name}`)}</button>{error && <p role="alert">{error}</p>}{result && <pre aria-label={tr(`Risultato prova ${tool.name}`, `Test result ${tool.name}`)}>{result}</pre>}</details>;
}

export function EndpointTools({ selected, onChange, disabled, onRegistryChange }: { selected: string[]; onChange: (ids: string[]) => void; disabled: boolean; onRegistryChange?: () => void }) {
  const { tr } = useUIPreferences();
  const [tools, setTools] = useState<Tool[]>([]), [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<string | null>(null), [open, setOpen] = useState(false);
  const [name, setName] = useState(''), [description, setDescription] = useState(''), [url, setUrl] = useState('');
  const [schema, setSchema] = useState(JSON.stringify(sampleSchema, null, 2)), [timeout, setTimeout] = useState(15);
  const [token, setToken] = useState(''), [clearToken, setClearToken] = useState(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  useEffect(() => { let cancelled = false; api<Tool[]>('/api/tools/endpoints').then(values => { if (!cancelled) setTools(values); }).catch(e => { if (!cancelled) setError(e.message); }).finally(() => { if (!cancelled) setLoading(false); }); return () => { cancelled = true; }; }, []);
  function edit(tool?: Tool) {
    setEditing(tool?.id ?? null); setName(tool?.name ?? ''); setDescription(tool?.description ?? ''); setUrl(tool?.url ?? ''); setSchema(JSON.stringify(tool?.input_schema ?? sampleSchema, null, 2)); setTimeout(tool?.timeout_seconds ?? 15); setToken(''); setClearToken(false); setError(''); setOpen(true);
  }
  async function save() {
    setBusy(true); setError('');
    try {
      const input_schema = JSON.parse(schema);
      const body = { name, description, url, input_schema, timeout_seconds: timeout, ...(clearToken ? { token: '' } : token ? { token } : {}) };
      const saved = await api<Tool>(editing ? `/api/tools/endpoints/${editing}` : '/api/tools/endpoints', body);
      setTools(await api<Tool[]>('/api/tools/endpoints')); setToken(''); setOpen(false); setEditing(null);
      if (!selected.includes(saved.id)) onChange([...selected, saved.id]);
      onRegistryChange?.();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function remove(tool: Tool) {
    setBusy(true); setError('');
    try { await api(`/api/tools/endpoints/${tool.id}/delete`, {}); setTools(previous => previous.filter(t => t.id !== tool.id)); if (selected.includes(tool.id)) onChange(selected.filter(id => id !== tool.id)); if (editing === tool.id) setOpen(false); setConfirmDeleteId(null); onRegistryChange?.(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const unavailable = selected.filter(id => !tools.some(t => t.id === id));
  return <section className="endpoint-tools"><div className="endpoint-tools-heading"><h3>{tr('Tool personalizzati', 'Custom tools')}</h3><button className="text-button" disabled={disabled || busy} onClick={() => edit()}><Plus size={13}/>{tr('Nuovo tool', 'New tool')}</button></div><p>{tr('Collega funzioni Python o altri servizi tramite un endpoint POST JSON. Seleziona i tool da offrire all’agente.', 'Connect Python functions or external services via a JSON POST endpoint. Select tools available to the agent.')}</p>
    {loading && <small>{tr('Caricamento tool…', 'Loading tools…')}</small>}{!loading && !tools.length && <div className="endpoint-empty"><Code2 size={19}/><span>{tr('La tua lista è vuota. Aggiungi il primo endpoint.', 'No tools yet. Add your first endpoint.')}</span></div>}
    {tools.map(tool => <article className={`endpoint-tool-card ${selected.includes(tool.id) ? 'enabled' : ''}`} key={tool.id}><label className="studio-checkbox"><input type="checkbox" aria-label={tr(`Usa tool ${tool.name}`, `Use tool ${tool.name}`)} checked={selected.includes(tool.id)} disabled={disabled || busy} onChange={e => onChange(e.target.checked ? [...selected, tool.id] : selected.filter(id => id !== tool.id))}/><strong>{tool.name}</strong></label><p>{tool.description}</p><code>{tool.url}</code><div className="endpoint-tool-actions"><button aria-label={tr(`Modifica tool ${tool.name}`, `Edit tool ${tool.name}`)} disabled={disabled || busy} onClick={() => edit(tool)}><Pencil size={12}/>{tr('Modifica', 'Edit')}</button>{confirmDeleteId !== tool.id ? <button aria-label={tr(`Elimina tool ${tool.name}`, `Delete tool ${tool.name}`)} disabled={disabled || busy} onClick={() => setConfirmDeleteId(tool.id)}><Trash2 size={12}/>{tr('Elimina', 'Delete')}</button> : <><button className="studio-remove" disabled={disabled || busy} onClick={() => remove(tool)}><Trash2 size={12}/>{tr('Conferma', 'Confirm')}</button><button className="text-button" disabled={disabled || busy} onClick={() => setConfirmDeleteId(null)}>{tr('Annulla', 'Cancel')}</button></>}</div><ToolProbe key={`${tool.id}-${tool.name}-${tool.url}`} tool={tool} disabled={disabled || busy}/></article>)}
    {!loading && unavailable.map(id => <div className="endpoint-missing" key={id}>{tr('Tool non disponibile', 'Tool unavailable')} · {id.slice(0, 8)}<button className="text-button" disabled={disabled || busy} onClick={() => onChange(selected.filter(item => item !== id))}>{tr('Scollega riferimento', 'Unlink reference')}</button></div>)}
    {open && <div className="endpoint-tool-form"><div className="endpoint-tools-heading"><h3>{editing ? tr('Modifica endpoint', 'Edit endpoint') : tr('Nuovo endpoint', 'New endpoint')}</h3><button aria-label={tr('Annulla modifica tool', 'Cancel tool edit')} onClick={() => { setOpen(false); setToken(''); }} disabled={busy}><X size={15}/></button></div><label>{tr('Nome del tool', 'Tool name')}<input aria-label={tr('Nome del tool', 'Tool name')} placeholder="sum" maxLength={64} disabled={disabled || busy} value={name} onChange={e => setName(e.target.value)}/></label><label>{tr('Descrizione per l’agente', 'Description for agent')}<textarea aria-label={tr('Descrizione del tool', 'Tool description')} rows={3} placeholder={tr('Somma due numeri. Usa a e b come parametri.', 'Add two numbers using a and b parameters.')} maxLength={2000} disabled={disabled || busy} value={description} onChange={e => setDescription(e.target.value)}/></label><label>Endpoint POST<input aria-label={tr('Endpoint del tool', 'Tool endpoint')} placeholder="http://127.0.0.1:8766/sum" disabled={disabled || busy} value={url} onChange={e => setUrl(e.target.value)}/></label><label>{tr('Parametri · JSON Schema', 'Parameters · JSON Schema')}<textarea className="endpoint-schema" aria-label={tr('Schema parametri del tool', 'Tool parameter schema')} rows={10} spellCheck={false} disabled={disabled || busy} value={schema} onChange={e => setSchema(e.target.value)}/></label><small>{tr('Lo schema descrive i parametri che l’agente invierà come corpo JSON all’endpoint.', 'The schema describes the parameters the agent will POST as JSON.')}</small><label>{tr('Timeout (secondi)', 'Timeout (seconds)')}<input aria-label={tr('Timeout del tool', 'Tool timeout')} type="number" min={1} max={60} disabled={disabled || busy} value={timeout} onChange={e => setTimeout(Number(e.target.value))}/></label><label>{tr('Token Bearer facoltativo', 'Optional Bearer token')}<input aria-label={tr('Token del tool', 'Tool token')} type="password" autoComplete="new-password" placeholder={editing && tools.find(t => t.id === editing)?.has_token ? tr('Token salvato · vuoto per mantenerlo', 'Token saved · leave blank to keep') : tr('Nessun token', 'No token')} disabled={disabled || busy || clearToken} value={token} onChange={e => setToken(e.target.value)}/></label>{editing && tools.find(t => t.id === editing)?.has_token && <label className="studio-checkbox"><input type="checkbox" disabled={disabled || busy} checked={clearToken} onChange={e => setClearToken(e.target.checked)}/>{tr('Rimuovi token salvato', 'Remove saved token')}</label>}<small>{editing ? tr('Le modifiche si applicano ai nodi che usano questo tool.', 'Changes apply to nodes using this tool.') : tr('Il nuovo tool verrà selezionato per questo nodo.', 'The new tool will be selected for this node.')} {tr('Il token è cifrato nel workspace e non viene mostrato all’agente.', 'Tokens are encrypted in the workspace and hidden from the agent.')}</small><button className="secondary-button" disabled={disabled || busy || !name.trim() || !description.trim() || !url.trim()} onClick={save}>{busy ? <LoaderCircle size={14} className="spin"/> : <Save size={14}/>}{tr('Salva tool', 'Save tool')}</button></div>}
    {error && <p role="alert">{error}</p>}<details className="endpoint-example"><summary><Code2 size={13}/>{tr('Esempio di funzione Python', 'Python function example')}</summary><p>{tr('Avvia il servizio di esempio del progetto, poi registra il tool con lo schema a/b precompilato.', 'Start the sample service and register the tool with the prefilled a/b schema.')}</p><pre>{'python examples/custom_tools.py\n\nPOST http://127.0.0.1:8766/sum\n{"a": 2, "b": 5}\n→ {"result": 7}'}</pre></details>
  </section>;
}
