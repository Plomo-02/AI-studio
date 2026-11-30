import { useEffect, useState } from 'react';
import { Save } from 'lucide-react';
import { api } from './api';
import type { Account } from './AccountGate';
import { ParsingFields } from './ParsingFields';

export type ParsingDefaults = { config: Record<string, unknown>; max_calls: number; max_tokens: number };

export function ParsingDefaultsPanel({ locked, onBusy, onSaved, model }: { locked: boolean; onBusy: (value: boolean) => void; onSaved: (user: Account) => void; model: string }) {
  const [value, setValue] = useState<ParsingDefaults | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState(''), [message, setMessage] = useState('');
  useEffect(() => { api<ParsingDefaults>('/api/account/parsing-defaults').then(setValue).catch(e => setError(e.message)); }, []);
  const disabled = locked || busy || !value;
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!value) return; setBusy(true); onBusy(true); setError(''); setMessage('');
    try { const user = await api<Account>('/api/account/parsing-defaults', value); onSaved(user); setMessage('Predefiniti salvati per il tuo account. Saranno usati nei nuovi caricamenti; le importazioni esistenti mantengono le proprie impostazioni.'); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); onBusy(false); }
  }
  return <form className="panel setup-card parsing-defaults-panel" onSubmit={save}><div className="setup-heading"><div><span className="eyebrow">02 / PREDEFINITI</span><h2>Predefiniti di parsing.</h2><p>Scegli una volta come leggere PDF e Markdown. Queste impostazioni appartengono al tuo account e vengono ereditate dai nuovi caricamenti, senza selezionare un file.</p></div></div>{error && <p className="setup-error" role="alert">{error}</p>}{message && <p className="setup-success" role="status">{message}</p>}{value && <><details className="setup-details"><summary>Modifica predefiniti: OCR, tabelle, immagini e parser</summary><fieldset disabled={disabled}><ParsingFields value={value.config} onChange={(key, v) => { setValue(previous => previous ? { ...previous, config: { ...previous.config, [key]: v } } : previous); setMessage(''); }} disabled={disabled} model={model} labelPrefix="Predefinito · "/><div className="setup-grid"><label>Massimo chiamate parsing predefinito<input aria-label="Massimo chiamate parsing predefinito" type="number" min={0} max={500} value={value.max_calls} onChange={e => setValue({ ...value, max_calls: Number(e.target.value) })}/></label><label>Budget token parsing predefinito<input aria-label="Budget token parsing predefinito" type="number" min={1000} max={5000000} value={value.max_tokens} onChange={e => setValue({ ...value, max_tokens: Number(e.target.value) })}/></label></div></fieldset></details><div className="setup-actions"><button type="submit" className="primary-button" disabled={disabled}><Save size={15}/>Salva predefiniti di parsing</button><button type="button" className="secondary-button" disabled={disabled} onClick={() => { setError(''); api<ParsingDefaults>('/api/account/parsing-defaults').then(setValue).catch(e => setError(e.message)); }}>Ricarica predefiniti salvati</button></div><small>Il salvataggio non esegue modelli e non rielabora i documenti già indicizzati. Puoi applicare i predefiniti anche a un'importazione esistente con il pulsante dedicato.</small></>}</form>;
}
