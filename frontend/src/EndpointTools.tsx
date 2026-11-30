import { useEffect, useState } from 'react';
import { Code2, LoaderCircle, Pencil, Play, Plus, Save, Trash2, X } from 'lucide-react';

type Tool = { id: string; name: string; description: string; url: string; input_schema: Record<string, unknown>; timeout_seconds: number; has_token: boolean };
const sampleSchema = { type: 'object', properties: { a: { type: 'number' }, b: { type: 'number' } }, required: ['a', 'b'], additionalProperties: false };
async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) ? data.detail.map((e: { msg: string }) => e.msg).join('; ') : 'Impossibile completare l’operazione.');
  return data;
}

function ToolProbe({ tool, disabled }: { tool: Tool; disabled: boolean }) {
  const [argumentsText, setArgumentsText] = useState('{}');
  const [result, setResult] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true); setResult(''); setError('');
    try { const data = await api<{ result: unknown }>(`/api/tools/endpoints/${tool.id}/test`, { arguments: JSON.parse(argumentsText) }); setResult(JSON.stringify(data.result, null, 2)); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <details className="endpoint-probe"><summary><Play size={12}/>Prova endpoint</summary><p>Invia questi parametri al tool salvato.</p><textarea aria-label={`Parametri di prova ${tool.name}`} rows={3} value={argumentsText} disabled={disabled || busy} onChange={e => setArgumentsText(e.target.value)}/><button className="secondary-button" disabled={disabled || busy} onClick={run}>{busy ? <LoaderCircle size={13} className="spin"/> : <Play size={13}/>}Esegui prova {tool.name}</button>{error && <p role="alert">{error}</p>}{result && <pre aria-label={`Risultato prova ${tool.name}`}>{result}</pre>}</details>;
}

export function EndpointTools({ selected, onChange, disabled, onRegistryChange }: { selected: string[]; onChange: (ids: string[]) => void; disabled: boolean; onRegistryChange?: () => void }) {
  const [tools, setTools] = useState<Tool[]>([]), [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<string | null>(null), [open, setOpen] = useState(false);
  const [name, setName] = useState(''), [description, setDescription] = useState(''), [url, setUrl] = useState('');
  const [schema, setSchema] = useState(JSON.stringify(sampleSchema, null, 2)), [timeout, setTimeout] = useState(15);
  const [token, setToken] = useState(''), [clearToken, setClearToken] = useState(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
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
    try { await api(`/api/tools/endpoints/${tool.id}/delete`, {}); setTools(previous => previous.filter(t => t.id !== tool.id)); if (selected.includes(tool.id)) onChange(selected.filter(id => id !== tool.id)); if (editing === tool.id) setOpen(false); onRegistryChange?.(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const unavailable = selected.filter(id => !tools.some(t => t.id === id));
  return <section className="endpoint-tools"><div className="endpoint-tools-heading"><h3>Tool personalizzati</h3><button className="text-button" disabled={disabled || busy} onClick={() => edit()}><Plus size={13}/>Nuovo tool</button></div><p>Collega funzioni Python o altri servizi tramite un endpoint POST JSON. Seleziona i tool da offrire all’agente.</p>
    {loading && <small>Caricamento tool…</small>}{!loading && !tools.length && <div className="endpoint-empty"><Code2 size={19}/><span>La tua lista è vuota. Aggiungi il primo endpoint.</span></div>}
    {tools.map(tool => <article className={`endpoint-tool-card ${selected.includes(tool.id) ? 'enabled' : ''}`} key={tool.id}><label className="studio-checkbox"><input type="checkbox" aria-label={`Usa tool ${tool.name}`} checked={selected.includes(tool.id)} disabled={disabled || busy} onChange={e => onChange(e.target.checked ? [...selected, tool.id] : selected.filter(id => id !== tool.id))}/><strong>{tool.name}</strong></label><p>{tool.description}</p><code>{tool.url}</code><div className="endpoint-tool-actions"><button aria-label={`Modifica tool ${tool.name}`} disabled={disabled || busy} onClick={() => edit(tool)}><Pencil size={12}/>Modifica</button><button aria-label={`Elimina tool ${tool.name}`} disabled={disabled || busy} onClick={() => remove(tool)}><Trash2 size={12}/>Elimina</button></div><ToolProbe key={`${tool.id}-${tool.name}-${tool.url}`} tool={tool} disabled={disabled || busy}/></article>)}
    {!loading && unavailable.map(id => <div className="endpoint-missing" key={id}>Tool non disponibile · {id.slice(0, 8)}<button className="text-button" disabled={disabled || busy} onClick={() => onChange(selected.filter(item => item !== id))}>Scollega riferimento</button></div>)}
    {open && <div className="endpoint-tool-form"><div className="endpoint-tools-heading"><h3>{editing ? 'Modifica endpoint' : 'Nuovo endpoint'}</h3><button aria-label="Annulla modifica tool" onClick={() => { setOpen(false); setToken(''); }} disabled={busy}><X size={15}/></button></div><label>Nome del tool<input aria-label="Nome del tool" placeholder="somma" maxLength={64} disabled={disabled || busy} value={name} onChange={e => setName(e.target.value)}/></label><label>Descrizione per l’agente<textarea aria-label="Descrizione del tool" rows={3} placeholder="Somma due numeri. Usa a e b come parametri." maxLength={2000} disabled={disabled || busy} value={description} onChange={e => setDescription(e.target.value)}/></label><label>Endpoint POST<input aria-label="Endpoint del tool" placeholder="http://127.0.0.1:8766/somma" disabled={disabled || busy} value={url} onChange={e => setUrl(e.target.value)}/></label><label>Parametri · JSON Schema<textarea className="endpoint-schema" aria-label="Schema parametri del tool" rows={10} spellCheck={false} disabled={disabled || busy} value={schema} onChange={e => setSchema(e.target.value)}/></label><small>Lo schema descrive i parametri che l’agente invierà come corpo JSON all’endpoint.</small><label>Timeout (secondi)<input aria-label="Timeout del tool" type="number" min={1} max={60} disabled={disabled || busy} value={timeout} onChange={e => setTimeout(Number(e.target.value))}/></label><label>Token Bearer facoltativo<input aria-label="Token del tool" type="password" autoComplete="new-password" placeholder={editing && tools.find(t => t.id === editing)?.has_token ? 'Token salvato · vuoto per mantenerlo' : 'Nessun token'} disabled={disabled || busy || clearToken} value={token} onChange={e => setToken(e.target.value)}/></label>{editing && tools.find(t => t.id === editing)?.has_token && <label className="studio-checkbox"><input type="checkbox" disabled={disabled || busy} checked={clearToken} onChange={e => setClearToken(e.target.checked)}/>Rimuovi token salvato</label>}<small>{editing ? 'Le modifiche si applicano ai nodi che usano questo tool.' : 'Il nuovo tool verrà selezionato per questo nodo.'} Il token è cifrato nel tuo account e non viene mostrato all’agente.</small><button className="secondary-button" disabled={disabled || busy || !name.trim() || !description.trim() || !url.trim()} onClick={save}>{busy ? <LoaderCircle size={14} className="spin"/> : <Save size={14}/>}Salva tool</button></div>}
    {error && <p role="alert">{error}</p>}<details className="endpoint-example"><summary><Code2 size={13}/>Esempio di funzione Python</summary><p>Avvia il servizio di esempio del progetto, poi registra il tool somma con lo schema a/b precompilato.</p><pre>{'.venv\\Scripts\\python.exe examples\\custom_tools.py\n\nPOST http://127.0.0.1:8766/somma\n{"a": 2, "b": 5}\n→ {"risultato": 7}'}</pre></details>
  </section>;
}
