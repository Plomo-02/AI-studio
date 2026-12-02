import { useEffect, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { api } from './api';
import { ProviderOverrideField } from './ProviderOverrideField';
import { StringListInput } from './StringListInput';

type Props = { kind: string; value: Record<string, unknown>; onChange: (key: string, value: unknown) => void; disabled: boolean; model: string; onRegistryChange?: () => void };
type Connection = { id: string; name: string; provider: string };
export function RouterFields({ kind, value, onChange, disabled, model, onRegistryChange }: Props) {
  const [connections, setConnections] = useState<Connection[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState(false), [showForm, setShowForm] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [name, setName] = useState(''), [url, setUrl] = useState(''), [token, setToken] = useState('');
  const provider = String(value.mode ?? 'llm'), isDecision = ['jev', 'laya'].includes(provider);
  const providerConnections = connections.filter(c => c.provider === provider);
  const selected = providerConnections.find(c => c.id === value.connection_id);
  useEffect(() => { setName(''); setUrl(''); setToken(''); setShowForm(false); setConfirmDeleteId(null); }, [provider]);
  useEffect(() => { setConfirmDeleteId(null); }, [value.connection_id]);
  useEffect(() => { api<Connection[]>('/api/decisions/connections').then(setConnections).catch(e => setError(e.message)); }, []);
  const field = (key: string, label: string, placeholder = '') => <label>{label}<input aria-label={label} disabled={disabled} placeholder={placeholder} value={String(value[key] ?? '')} onChange={e => onChange(key, e.target.value || null)}/></label>;
  const number = (key: string, label: string, fallback: number) => <label>{label}<input type="number" min="0" max="1" step="0.05" aria-label={label} disabled={disabled} value={Number(value[key] ?? fallback)} onChange={e => onChange(key, Number(e.target.value))}/></label>;
  async function create() { setBusy(true); setError(''); setConfirmDeleteId(null); try { const result = await api<Connection>('/api/decisions/connections', { name: name || provider, provider, url: url || (provider === 'jev' ? 'https://api.typesafe.ai/v1/systemone' : 'http://127.0.0.1:8001/v1/systemone'), token }); setConnections(await api<Connection[]>('/api/decisions/connections')); onChange('connection_id', result.id); setToken(''); setShowForm(false); onRegistryChange?.(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }
  async function removeSelected() {
    if (!selected) return;
    const removed = selected;
    setBusy(true);
    setError('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/decisions/connections/${removed.id}`);
      setConnections(previous => previous.filter(c => c.id !== removed.id));
      setConfirmDeleteId(null);
      onChange('connection_id', null);
      onRegistryChange?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return <><label>Istruzione della decisione<textarea aria-label="Istruzione della decisione" rows={5} disabled={disabled} maxLength={12000} value={String(value.prompt ?? '')} onChange={e => onChange('prompt', e.target.value)}/></label><label>Come decidere<select aria-label="Come decidere" disabled={disabled} value={provider} onChange={e => { onChange('mode', e.target.value); onChange('connection_id', null); onChange('decision_model', e.target.value === 'laya' ? 'multilingual' : 'jev-latest'); }}>{kind !== 'decision' && <><option value="llm">Modello generativo · OpenRouter</option><option value="keywords">Parole chiave · locale</option></>}<option value="jev">Jev · TypeSafe System One</option><option value="laya">Laya · server locale</option></select></label>
    {isDecision ? <>
      <label>Connessione decision model
        <select aria-label="Connessione decision model" disabled={disabled || busy} value={String(value.connection_id ?? '')} onChange={e => onChange('connection_id', e.target.value || null)}>
          <option value="">Configura una connessione…</option>
          {!!value.connection_id && !selected && <option value={String(value.connection_id)}>Connessione assente in questo account</option>}
          {providerConnections.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </label>
      {field('decision_model', 'Modello decisionale', provider === 'jev' ? 'jev-latest' : 'multilingual')}
      <div className="integration-actions">
        <button type="button" className="secondary-button" disabled={disabled || busy} onClick={() => { setConfirmDeleteId(null); setShowForm(!showForm); }}><Plus size={14}/>Collega {provider === 'jev' ? 'Jev' : 'Laya'}</button>
        {selected && confirmDeleteId !== selected.id && <button type="button" className="studio-remove" aria-label={`Elimina connessione ${selected.name}`} disabled={disabled || busy} onClick={() => setConfirmDeleteId(selected.id)}><Trash2 size={14}/>Elimina connessione</button>}
      </div>
      {selected && confirmDeleteId === selected.id && (
        <div className="integration-confirm" role="group" aria-label={`Conferma eliminazione ${selected.name}`}>
          <span>Eliminare «{selected.name}»?</span>
          <button type="button" className="studio-remove" disabled={disabled || busy} onClick={removeSelected}><Trash2 size={14}/>Conferma eliminazione</button>
          <button type="button" className="text-button" disabled={disabled || busy} onClick={() => setConfirmDeleteId(null)}>Annulla</button>
        </div>
      )}
      {showForm && <div className="mcp-connection-form"><label>Nome connessione decisionale<input aria-label="Nome connessione decisionale" disabled={disabled || busy} value={name} onChange={e => setName(e.target.value)}/></label><label>Endpoint decision model<input aria-label="Endpoint decision model" disabled={disabled || busy} placeholder={provider === 'jev' ? 'https://api.typesafe.ai/v1/systemone' : 'http://127.0.0.1:8001/v1/systemone'} value={url} onChange={e => setUrl(e.target.value)}/></label><label>Chiave API decision model<input aria-label="Chiave API decision model" type="password" autoComplete="new-password" disabled={disabled || busy} value={token} onChange={e => setToken(e.target.value)}/></label><button type="button" className="primary-button" disabled={disabled || busy} onClick={create}>Salva connessione decisionale</button><small>{provider === 'laya' ? 'Collega un server laya-serve con API /v1/systemone. La configurazione non scarica i pesi del modello.' : 'Usa la tua chiave TypeSafe. È conservata cifrata e non viene inclusa nel grafo.'}</small></div>}{number('confidence_threshold', 'Confidenza minima', .6)}<label>Se la confidenza è bassa<select aria-label="Percorso di riserva" disabled={disabled} value={String(value.fallback ?? 'b')} onChange={e => onChange('fallback', e.target.value)}><option value="a">Percorso A{kind === 'complexity_router' ? ' · facile' : ''}</option><option value="b">Percorso B{kind === 'complexity_router' ? ' · difficile' : ''}</option></select></label></> : provider === 'llm' ? <><ProviderOverrideField providerId={value.provider_id as string | null | undefined} modelValue={value.model as string | null | undefined} onProviderChange={v => onChange('provider_id', v)} onModelChange={v => onChange('model', v)} disabled={disabled} capability="chat" label="Profilo AI del router"/>{field('model', 'Modello che decide', model)}</> : <label>Parole che attivano A<StringListInput label="Parole chiave router" disabled={disabled} value={(value.keywords ?? []) as string[]} onChange={values => onChange('keywords', values)}/></label>}
    {field('route_a', kind === 'complexity_router' ? 'Criterio facile · A' : 'Percorso A')}{field('route_b', kind === 'complexity_router' ? 'Criterio difficile · B' : 'Percorso B')}
    {kind === 'decision' && <><label>Tipo di decisione<select aria-label="Tipo di decisione" disabled={disabled} value={String(value.question_type ?? 'choice')} onChange={e => onChange('question_type', e.target.value)}><option value="choice">Choice · scegli A o B</option><option value="noul">Noul · probabilità di A</option><option value="score">Score · da B (0) ad A (1)</option></select></label>{value.question_type !== 'choice' && number('threshold', 'Soglia per scegliere A', .5)}<small>L’uscita decisione contiene risposta tipizzata, confidenza e percorso realmente scelto. Non produce testo generativo.</small></>}
    {kind === 'complexity_router' && <>{field('easy_model', 'Modello per richieste facili', 'vendor/model')}{field('hard_model', 'Modello per richieste difficili', 'vendor/model')}<small>Collega domanda e modello alle porte corrispondenti di un agente o di Risposta. Oppure collega le uscite facile/difficile a due rami separati: viene eseguito solo quello scelto.</small></>}
    {kind === 'router' && <small>Collega A e B a due rami e riunisci le risposte con Seleziona risposta. Solo il ramo attivo viene eseguito.</small>}{error && <p role="alert">{error}</p>}
  </>;
}
