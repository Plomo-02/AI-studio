import { useEffect, useState, type ReactNode } from 'react';
import { BookOpen, LoaderCircle, LockKeyhole } from 'lucide-react';
import './setup.css';
import { setStorageAccount } from './userStorage';

export type Account = { id: string; username: string; owner: boolean; settings: Record<string, unknown>; key_configured: boolean; key_persisted: boolean; local_key_available: boolean };
export async function setupApi<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, body instanceof FormData ? { method: 'POST', body } : body === undefined ? undefined : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Controlla i parametri della richiesta.');
  return data as T;
}


export function AccountGate({ children }: { children: (user: Account | null, logout: () => void) => ReactNode }) {
  const [loading, setLoading] = useState(true), [managed, setManaged] = useState(true), [user, setUser] = useState<Account | null>(null);
  const [hasUsers, setHasUsers] = useState(false), [register, setRegister] = useState(false), [username, setUsername] = useState(''), [password, setPassword] = useState(''), [claim, setClaim] = useState(false), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => { fetch('/api/auth/status').then(async r => { if (r.status === 404) { setManaged(false); return; } if (!r.ok) throw new Error('Server non disponibile'); const s = await r.json(); setStorageAccount(s.user?.id ?? null); setUser(s.user); setHasUsers(s.has_users); setRegister(!s.has_users); }).catch(e => setError(e.message)).finally(() => setLoading(false)); }, []);
  async function authenticate(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try { const next = await setupApi<Account>(`/api/auth/${register ? 'register' : 'login'}`, { username, password, claim_existing: claim }); setStorageAccount(next.id, register && claim && !hasUsers); setPassword(''); setUser(next); setHasUsers(true); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function logout() { try { await setupApi('/api/account/logout', {}); setStorageAccount(null); setUser(null); setPassword(''); setRegister(false); } catch (e) { setError((e as Error).message); } }
  if (loading) return <div className="account-screen"><LoaderCircle className="spin"/>Caricamento del laboratorio…</div>;
  if (!managed || user) return <>{children(user, logout)}</>;
  return <div className="account-screen"><form className="panel account-card" onSubmit={authenticate}><BookOpen size={30}/><span className="eyebrow">AI STUDIO · IL TUO LABORATORIO</span><h1>{register ? 'Crea il tuo account.' : 'Accedi al laboratorio.'}</h1><p>Documenti, conversazioni, Flowgraph e configurazione OpenRouter separati per account.</p><label>Nome utente<input aria-label="Nome utente" required minLength={3} maxLength={60} pattern="[a-zA-Z0-9_.@-]+" autoComplete="username" value={username} onChange={e => setUsername(e.target.value)}/></label><label>Password<input aria-label="Password" required minLength={10} maxLength={256} type="password" autoComplete={register ? 'new-password' : 'current-password'} value={password} onChange={e => setPassword(e.target.value)}/><small>Almeno 10 caratteri.</small></label>{register && !hasUsers && <label className="setup-check"><input type="checkbox" aria-label="Associa laboratorio esistente" checked={claim} onChange={e => setClaim(e.target.checked)}/>Associa a questo primo account il laboratorio locale esistente. La chiave .env potrà essere importata in seguito.</label>}{error && <p role="alert" className="setup-error">{error}</p>}<button className="primary-button" disabled={busy}>{busy ? <LoaderCircle size={16} className="spin"/> : <LockKeyhole size={16}/>} {register ? 'Crea account' : 'Accedi'}</button><button className="text-button" type="button" disabled={busy} onClick={() => { setRegister(!register); setError(''); }}>{register ? 'Ho già un account' : 'Crea un nuovo account'}</button></form></div>;
}
