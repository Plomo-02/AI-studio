import { useEffect, useState, type ReactNode } from 'react';
import { BookOpen, LoaderCircle, LockKeyhole } from 'lucide-react';
import './setup.css';
import { api, ApiError, setUnauthorizedHandler } from './api';
import { setStorageAccount } from './userStorage';

export type Account = { id: string; username: string; owner: boolean; settings: Record<string, unknown>; key_configured: boolean; key_persisted: boolean; local_key_available: boolean };

export function AccountGate({ children }: { children: (user: Account | null, logout: () => void) => ReactNode }) {
  const [loading, setLoading] = useState(true), [managed, setManaged] = useState(true), [user, setUser] = useState<Account | null>(null);
  const [hasUsers, setHasUsers] = useState(false), [register, setRegister] = useState(false), [username, setUsername] = useState(''), [password, setPassword] = useState(''), [claim, setClaim] = useState(false), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setStorageAccount(null);
      setUser(null);
      setPassword('');
      setRegister(false);
      setError('Sessione scaduta. Accedi di nuovo.');
    });
    return () => setUnauthorizedHandler(null);
  }, []);
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    api.get<{ user: Account | null; has_users: boolean }>('/api/auth/status', {
      signal: controller.signal,
      handleUnauthorized: false,
      fallbackMessage: 'Server non disponibile',
    }).then(s => {
      if (!active) return;
      setStorageAccount(s.user?.id ?? null);
      setUser(s.user);
      setHasUsers(s.has_users);
      setRegister(!s.has_users);
    }).catch(e => {
      if (!active || (e instanceof Error && e.name === 'AbortError')) return;
      if (e instanceof ApiError && e.status === 404) {
        setManaged(false);
        return;
      }
      setError((e as Error).message);
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; controller.abort(); };
  }, []);
  async function authenticate(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    const cleanUsername = username.trim();
    if (cleanUsername !== username) setUsername(cleanUsername);
    try { const next = await api.post<Account>(`/api/auth/${register ? 'register' : 'login'}`, { username: cleanUsername, password, claim_existing: claim }, { handleUnauthorized: false }); setStorageAccount(next.id, register && claim && !hasUsers); setPassword(''); setUser(next); setHasUsers(true); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function logout() { try { await api.post('/api/account/logout', {}); setStorageAccount(null); setUser(null); setPassword(''); setRegister(false); } catch (e) { setError((e as Error).message); } }
  if (loading) return <div className="account-screen"><LoaderCircle className="spin"/>Caricamento del laboratorio…</div>;
  if (!managed || user) return <>{children(user, logout)}</>;
  return <div className="account-screen"><form className="panel account-card" onSubmit={authenticate}><BookOpen size={30}/><span className="eyebrow">AI STUDIO · IL TUO LABORATORIO</span><h1>{register ? 'Crea il tuo account.' : 'Accedi al laboratorio.'}</h1><p>Documenti, conversazioni, Flowgraph e configurazione OpenRouter separati per account.</p><label>Nome utente<input aria-label="Nome utente" required minLength={3} maxLength={60} pattern="[a-zA-Z0-9_.@\-]+" autoComplete="username" value={username} onChange={e => setUsername(e.target.value)}/><small>3–60 caratteri senza spazi: lettere, numeri, <code>.</code> <code>_</code> <code>@</code> <code>-</code>.</small></label><label>Password<input aria-label="Password" required minLength={10} maxLength={256} type="password" autoComplete={register ? 'new-password' : 'current-password'} value={password} onChange={e => setPassword(e.target.value)}/><small>Da 10 a 256 caratteri (lettere, numeri e simboli consentiti) · {password.length}/10+ caratteri.</small></label>{register && !hasUsers && <label className="setup-check"><input type="checkbox" aria-label="Associa laboratorio esistente" checked={claim} onChange={e => setClaim(e.target.checked)}/>Associa a questo primo account il laboratorio locale esistente. La chiave .env potrà essere importata in seguito.</label>}{error && <p role="alert" className="setup-error">{error}</p>}<button className="primary-button" disabled={busy}>{busy ? <LoaderCircle size={16} className="spin"/> : <LockKeyhole size={16}/>} {register ? 'Crea account' : 'Accedi'}</button><button className="text-button" type="button" disabled={busy} onClick={() => { setRegister(!register); setError(''); }}>{register ? 'Ho già un account' : 'Crea un nuovo account'}</button></form></div>;
}
