import { useEffect, useState } from 'react';
import { Check, ExternalLink, LoaderCircle, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { api as integrationApi } from './api';
import { StringListInput } from './StringListInput';

type Connection = { id: string; name: string; url: string; protocol: string; auth?: string; authorized?: boolean };
type Provider = { id: string; name: string; url: string; description: string; docs: string; auth: string; needs_client: boolean; scope: string };
type Tool = { name: string; description?: string; annotations?: { readOnlyHint?: boolean } };
export function MCPConnections({ value, onChange, disabled, onRegistryChange }: { value: Record<string, unknown>; onChange: (key: string, value: unknown) => void; disabled: boolean; onRegistryChange?: () => void }) {
  const [connections, setConnections] = useState<Connection[]>([]), [catalog, setCatalog] = useState<Provider[]>([]);
  const [tools, setTools] = useState<Tool[]>([]), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [formOpen, setFormOpen] = useState(false), [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [form, setForm] = useState({ name: '', url: '', token: '', protocol: '2025-11-25', auth: 'bearer', provider: 'custom', client_id: '', client_secret: '', scope: '' });
  const selected = connections.find(c => c.id === value.connection_id);
  const reload = async () => { const rows = await integrationApi<Connection[]>('/api/mcp/connections'); setConnections(rows); return rows; };
  useEffect(() => {
    let active = true;
    Promise.all([integrationApi<Connection[]>('/api/mcp/connections'), integrationApi<Provider[]>('/api/mcp/catalog')]).then(([rows, providers]) => { if (active) { setConnections(rows); setCatalog(providers); } }).catch(e => { if (active) setError(e.message); });
    const refresh = () => { reload().catch(e => setError(e.message)); onRegistryChange?.(); };
    window.addEventListener('focus', refresh);
    return () => { active = false; window.removeEventListener('focus', refresh); };
  }, []);
  useEffect(() => { setTools([]); setNotice(''); setConfirmDeleteId(null); }, [value.connection_id]);
  async function perform(action: () => Promise<void>) { setBusy(true); setError(''); setNotice(''); try { await action(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }
  async function create() {
    setConfirmDeleteId(null);
    const created = await integrationApi<Connection>('/api/mcp/connections', form);
    await reload(); onChange('connection_id', created.id); onRegistryChange?.(); setFormOpen(false); setForm(v => ({ ...v, token: '', client_secret: '' }));
    setNotice(created.auth === 'oauth' ? 'Connessione salvata. Ora accedi al servizio.' : 'Connessione selezionata. Verifica gli strumenti disponibili.');
  }
  async function removeSelected() {
    if (!selected) return;
    const removed = selected;
    await integrationApi.delete<{ deleted: boolean }>(`/api/mcp/connections/${removed.id}`);
    setConnections(previous => previous.filter(c => c.id !== removed.id));
    setTools([]);
    setConfirmDeleteId(null);
    onChange('connection_id', null);
    onRegistryChange?.();
    setNotice(`Connessione «${removed.name}» eliminata.`);
  }
  async function authorize() {
    setConfirmDeleteId(null);
    const popup = window.open('about:blank', '_blank');
    try { const result = await integrationApi<{ authorization_url: string }>(`/api/mcp/connections/${value.connection_id}/authorize`, {}); if (popup) { popup.opener = null; popup.location.href = result.authorization_url; } else window.location.assign(result.authorization_url); setNotice('Completa l’accesso nella finestra del servizio, poi torna qui.'); }
    catch (e) { popup?.close(); throw e; }
  }
  const field = (key: keyof typeof form, label: string, type = 'text') => <label>{label}<input aria-label={label} type={type} disabled={disabled || busy} autoComplete={type === 'password' ? 'new-password' : undefined} value={form[key]} onChange={e => setForm(v => ({ ...v, [key]: e.target.value }))}/></label>;
  return <div className="integration-settings">
    <div className="integration-intro"><strong>Le tue connessioni</strong><p>Salva un servizio nel tuo account, autorizzalo e scegli quali strumenti può usare l’agente.</p></div>
    <label>Connessione MCP<select aria-label="Connessione MCP" disabled={disabled || busy} value={String(value.connection_id ?? '')} onChange={e => onChange('connection_id', e.target.value || null)}><option value="">{connections.length ? 'Scegli una connessione…' : 'Aggiungi un servizio qui sotto'}</option>{!!value.connection_id && !selected && <option value={String(value.connection_id)}>Connessione assente in questo account</option>}{connections.map(c => <option key={c.id} value={c.id}>{c.name}{c.auth === 'oauth' && !c.authorized ? ' · accesso da completare' : ''}</option>)}</select></label>
    <div className="integration-actions">
      <button type="button" className="secondary-button" disabled={disabled || busy} onClick={() => perform(async () => { setConfirmDeleteId(null); await reload(); onRegistryChange?.(); })}><RefreshCw size={14}/>Aggiorna connessioni</button>
      {selected?.auth === 'oauth' && <button type="button" className="primary-button" disabled={disabled || busy} onClick={() => perform(authorize)}><ExternalLink size={14}/>{selected.authorized ? 'Rinnova accesso' : 'Accedi al servizio'}</button>}
      {selected && confirmDeleteId !== selected.id && <button type="button" className="studio-remove" aria-label={`Elimina connessione ${selected.name}`} disabled={disabled || busy} onClick={() => setConfirmDeleteId(selected.id)}><Trash2 size={14}/>Elimina connessione</button>}
    </div>
    {selected && confirmDeleteId === selected.id && (
      <div className="integration-confirm" role="group" aria-label={`Conferma eliminazione ${selected.name}`}>
        <span>Eliminare «{selected.name}»?</span>
        <button type="button" className="studio-remove" disabled={disabled || busy} onClick={() => perform(removeSelected)}><Trash2 size={14}/>Conferma eliminazione</button>
        <button type="button" className="text-button" disabled={disabled || busy} onClick={() => setConfirmDeleteId(null)}>Annulla</button>
      </div>
    )}
    {selected && <><small className="integration-address">{selected.url}</small><button className="secondary-button" disabled={disabled || busy || (selected.auth === 'oauth' && !selected.authorized)} onClick={() => perform(async () => { const result = await integrationApi<{ tools: Tool[] }>(`/api/mcp/connections/${selected.id}/inspect`, {}); setTools(result.tools); setNotice(`${result.tools.length} strumenti trovati.`); })}>{busy ? <LoaderCircle size={14} className="spin"/> : <Check size={14}/>}Verifica strumenti MCP</button></>}
    {tools.map(t => { const allowed = (value.allowed_tools ?? []) as string[]; const available = value.allow_writes === true || t.annotations?.readOnlyHint === true; return <label className="mcp-tool" key={t.name}><input type="checkbox" aria-label={`Consenti ${t.name}`} disabled={disabled || !available} checked={value.tools_selection !== 'selected' && !allowed.length || allowed.includes(t.name)} onChange={e => { const current = allowed.length || value.tools_selection === 'selected' ? allowed : tools.filter(t => value.allow_writes === true || t.annotations?.readOnlyHint === true).map(t => t.name); onChange('tools_selection', 'selected'); onChange('allowed_tools', e.target.checked ? [...new Set([...current, t.name])] : current.filter(n => n !== t.name)); }}/><strong>{t.name}</strong><small>{t.annotations?.readOnlyHint ? 'Sola lettura' : 'Può modificare dati / permessi non dichiarati'} · {t.description}</small></label>; })}
    <label className="studio-checkbox"><input type="checkbox" aria-label="Usa tutti gli strumenti permessi" disabled={disabled} checked={value.tools_selection !== 'selected' && !((value.allowed_tools ?? []) as string[]).length} onChange={e => { onChange('tools_selection', e.target.checked ? 'all' : 'selected'); onChange('allowed_tools', []); }}/>Usa tutti gli strumenti permessi</label><label>Strumenti consentiti<StringListInput label="Strumenti MCP consentiti" disabled={disabled} placeholder="Nomi separati da virgola" value={(value.allowed_tools ?? []) as string[]} onChange={values => { onChange('tools_selection', 'selected'); onChange('allowed_tools', values); }}/></label>{value.tools_selection === 'selected' && !((value.allowed_tools ?? []) as string[]).length && <small>Nessuno strumento selezionato: l’agente non riceverà tool da questa connessione.</small>}
    <label className="studio-checkbox"><input type="checkbox" disabled={disabled} checked={value.allow_writes === true} onChange={e => onChange('allow_writes', e.target.checked)}/>Consenti anche strumenti che modificano dati</label><small>All’inizio l’agente vede soltanto gli strumenti dichiarati di sola lettura dal server.</small>
    <h3 className="tool-section-heading">Aggiungi un servizio</h3><div className="mcp-provider-grid">{catalog.map(provider => <button key={provider.id} disabled={disabled || busy} className="mcp-provider-card" onClick={() => { setForm({ ...form, name: provider.name, provider: provider.id, url: provider.url, auth: provider.auth, token: '', client_secret: '', client_id: '', scope: provider.scope }); setFormOpen(true); }}><strong>{provider.name}</strong><small>{provider.description}</small><span><Plus size={13}/>Collega</span></button>)}</div>
    <button className="text-button" disabled={disabled || busy} onClick={() => { setForm(v => ({ ...v, provider: 'custom', name: '', url: '', token: '', client_secret: '', client_id: '', scope: '' })); setFormOpen(true); }}><Plus size={14}/>Server MCP personalizzato</button>
    {formOpen && <div className="mcp-connection-form">{field('name', 'Nome connessione MCP')}{field('url', 'Endpoint MCP')}<label>Accesso<select aria-label="Accesso MCP" disabled={disabled || busy} value={form.auth} onChange={e => setForm(v => ({ ...v, auth: e.target.value }))}><option value="bearer">Token Bearer / nessuna autenticazione</option><option value="oauth">Accedi con OAuth</option></select></label>{form.auth === 'bearer' ? field('token', 'Token MCP', 'password') : <>{field('client_id', 'Client ID OAuth (se richiesto)')}{field('client_secret', 'Client secret OAuth (se richiesto)', 'password')}{field('scope', 'Permessi OAuth')}<small>Redirect da registrare nel servizio: {window.location.origin}/api/mcp/oauth/callback. Se il servizio permette la registrazione automatica, lascia vuoto il Client ID.</small></>}<label>Protocollo<select aria-label="Protocollo MCP" disabled={disabled || busy} value={form.protocol} onChange={e => setForm(v => ({ ...v, protocol: e.target.value }))}><option value="2025-11-25">Automatico · negoziazione compatibile</option><option value="2025-06-18">2025-06-18</option><option value="2025-03-26">2025-03-26</option><option value="2026-07-28">2026-07-28 · senza sessione</option></select></label>{catalog.find(p => p.id === form.provider) && <a className="text-button" href={catalog.find(p => p.id === form.provider)!.docs} target="_blank" rel="noreferrer">Istruzioni del servizio<ExternalLink size={13}/></a>}<button className="primary-button" disabled={disabled || busy || !form.name.trim() || !form.url.trim()} onClick={() => perform(create)}><Plus size={14}/>Salva e seleziona connessione</button><button className="text-button" onClick={() => setFormOpen(false)}>Chiudi</button><small>Credenziali cifrate nel tuo account. Il grafo contiene solo il riferimento alla connessione.</small></div>}
    {notice && <p role="status" className="integration-notice">{notice}</p>}{error && <p role="alert" className="integration-error">{error}</p>}
  </div>;
}
