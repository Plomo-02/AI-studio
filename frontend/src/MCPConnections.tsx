import { useEffect, useState } from 'react';
import { Check, ExternalLink, LoaderCircle, Pencil, Plus, RefreshCw, Terminal, Trash2 } from 'lucide-react';
import { api as integrationApi } from './api';
import { StringListInput } from './StringListInput';
import { formatStdioArgs, parseEnvJson, parseStdioArgs } from './toolHelpers';

type Connection = {
  id: string;
  name: string;
  transport?: 'http' | 'stdio';
  url: string;
  command?: string;
  args?: string[];
  cwd?: string;
  has_env?: boolean;
  has_token?: boolean;
  protocol: string;
  auth?: string;
  authorized?: boolean;
  provider?: string;
  client_id?: string;
  scope?: string;
};
type Provider = {
  id: string;
  name: string;
  url: string;
  description: string;
  docs: string;
  auth: string;
  needs_client: boolean;
  scope: string;
};
type Tool = { name: string; description?: string; annotations?: { readOnlyHint?: boolean } };

const EMPTY_FORM = {
  name: '',
  transport: 'http' as 'http' | 'stdio',
  url: '',
  command: '',
  argsText: '',
  cwd: '',
  envText: '{}',
  token: '',
  protocol: '2025-11-25',
  auth: 'bearer',
  provider: 'custom',
  client_id: '',
  client_secret: '',
  scope: '',
};

export function MCPConnections({
  value,
  onChange,
  disabled,
  onRegistryChange,
  allowLocalExecution = false,
}: {
  value: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
  onRegistryChange?: () => void;
  allowLocalExecution?: boolean;
}) {
  const [connections, setConnections] = useState<Connection[]>([]);
  const [catalog, setCatalog] = useState<Provider[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [envTouched, setEnvTouched] = useState(false);
  const [tokenTouched, setTokenTouched] = useState(false);
  const [clientSecretTouched, setClientSecretTouched] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);

  const selected = connections.find(c => c.id === value.connection_id);
  const reload = async () => {
    const rows = await integrationApi<Connection[]>('/api/mcp/connections');
    setConnections(rows);
    return rows;
  };

  useEffect(() => {
    let active = true;
    Promise.all([
      integrationApi<Connection[]>('/api/mcp/connections'),
      integrationApi<Provider[]>('/api/mcp/catalog'),
    ])
      .then(([rows, providers]) => {
        if (active) {
          setConnections(rows);
          setCatalog(providers);
        }
      })
      .catch(e => {
        if (active) setError(e.message);
      });
    const refresh = () => {
      reload().catch(e => setError(e.message));
      onRegistryChange?.();
    };
    window.addEventListener('focus', refresh);
    return () => {
      active = false;
      window.removeEventListener('focus', refresh);
    };
  }, []);

  useEffect(() => {
    setTools([]);
    setNotice('');
    setConfirmDeleteId(null);
  }, [value.connection_id]);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function openNewForm(transport: 'http' | 'stdio' = 'http') {
    setEditingId(null);
    setEnvTouched(false);
    setTokenTouched(false);
    setClientSecretTouched(false);
    setForm({ ...EMPTY_FORM, transport });
    setFormOpen(true);
  }

  function openEditForm(conn: Connection) {
    setEditingId(conn.id);
    setEnvTouched(false);
    setTokenTouched(false);
    setClientSecretTouched(false);
    setForm({
      name: conn.name,
      transport: conn.transport === 'stdio' ? 'stdio' : 'http',
      url: conn.url || '',
      command: conn.command || '',
      argsText: formatStdioArgs(conn.args),
      cwd: conn.cwd || '',
      envText: '{}',
      token: '',
      protocol: conn.protocol || '2025-11-25',
      auth: conn.auth || 'bearer',
      provider: conn.provider || 'custom',
      client_id: conn.client_id || '',
      client_secret: '',
      scope: conn.scope || '',
    });
    setFormOpen(true);
  }

  async function saveConnectionForm() {
    setConfirmDeleteId(null);
    const payload: Record<string, unknown> = {
      name: form.name.trim(),
      transport: form.transport,
      protocol: form.protocol,
      provider: form.provider,
    };
    if (form.transport === 'stdio') {
      payload.url = '';
      payload.auth = 'bearer';
      payload.command = form.command.trim();
      payload.args = parseStdioArgs(form.argsText);
      payload.cwd = form.cwd.trim();
      if (!editingId || envTouched) {
        payload.env = parseEnvJson(form.envText);
      }
    } else {
      payload.url = form.url.trim();
      payload.auth = form.auth;
      payload.client_id = form.client_id;
      payload.scope = form.scope;
      if (!editingId || tokenTouched) {
        payload.token = form.token;
      }
      if (!editingId || clientSecretTouched) {
        payload.client_secret = form.client_secret;
      }
    }

    const saved = editingId
      ? await integrationApi.put<Connection>(`/api/mcp/connections/${editingId}`, payload)
      : await integrationApi.post<Connection>('/api/mcp/connections', payload);

    await reload();
    onChange('connection_id', saved.id);
    onRegistryChange?.();
    setFormOpen(false);
    setEditingId(null);
    setForm(EMPTY_FORM);
    setNotice(
      saved.transport === 'stdio'
        ? `Connessione MCP locale stdio «${saved.name}» salvata. Verifica gli strumenti disponibili.`
        : saved.auth === 'oauth'
          ? 'Connessione salvata. Ora accedi al servizio.'
          : 'Connessione selezionata. Verifica gli strumenti disponibili.',
    );
  }

  async function removeSelected() {
    if (!selected) return;
    const removed = selected;
    await integrationApi.delete<{ deleted: boolean }>(`/api/mcp/connections/${removed.id}`);
    setConnections(previous => previous.filter(c => c.id !== removed.id));
    setTools([]);
    setConfirmDeleteId(null);
    if (editingId === removed.id) {
      setFormOpen(false);
      setEditingId(null);
    }
    onChange('connection_id', null);
    onRegistryChange?.();
    setNotice(`Connessione «${removed.name}» eliminata.`);
  }

  async function authorize() {
    setConfirmDeleteId(null);
    const popup = window.open('about:blank', '_blank');
    try {
      const result = await integrationApi<{ authorization_url: string }>(
        `/api/mcp/connections/${value.connection_id}/authorize`,
        {},
      );
      if (popup) {
        popup.opener = null;
        popup.location.href = result.authorization_url;
      } else {
        window.location.assign(result.authorization_url);
      }
      setNotice('Completa l’accesso nella finestra del servizio, poi torna qui.');
    } catch (e) {
      popup?.close();
      throw e;
    }
  }

  const field = (
    key: keyof typeof form,
    label: string,
    type = 'text',
    placeholder?: string,
    onExtraChange?: () => void,
  ) => (
    <label>
      {label}
      <input
        aria-label={label}
        type={type}
        placeholder={placeholder}
        disabled={disabled || busy}
        autoComplete={type === 'password' ? 'new-password' : undefined}
        value={form[key]}
        onChange={e => {
          onExtraChange?.();
          setForm(v => ({ ...v, [key]: e.target.value }));
        }}
      />
    </label>
  );

  const canSave =
    form.name.trim().length > 0 &&
    (form.transport === 'stdio' ? form.command.trim().length > 0 : form.url.trim().length > 0);

  return (
    <div className="integration-settings">
      <div className="integration-intro">
        <strong>Le tue connessioni</strong>
        <p>
          Salva un servizio MCP HTTP o locale <code>stdio</code> nel tuo workspace, autorizzalo e
          scegli quali strumenti può usare l’agente.
        </p>
      </div>
      <label>
        Connessione MCP
        <select
          aria-label="Connessione MCP"
          disabled={disabled || busy}
          value={String(value.connection_id ?? '')}
          onChange={e => onChange('connection_id', e.target.value || null)}
        >
          <option value="">
            {connections.length ? 'Scegli una connessione…' : 'Aggiungi un servizio qui sotto'}
          </option>
          {!!value.connection_id && !selected && (
            <option value={String(value.connection_id)}>Connessione assente in questo workspace</option>
          )}
          {connections.map(c => (
            <option key={c.id} value={c.id}>
              {c.name} · {c.transport === 'stdio' ? 'stdio' : 'HTTP'}
              {c.auth === 'oauth' && !c.authorized ? ' · accesso da completare' : ''}
            </option>
          ))}
        </select>
      </label>
      <div className="integration-actions">
        <button
          type="button"
          className="secondary-button"
          disabled={disabled || busy}
          onClick={() =>
            perform(async () => {
              setConfirmDeleteId(null);
              await reload();
              onRegistryChange?.();
            })
          }
        >
          <RefreshCw size={14} />
          Aggiorna connessioni
        </button>
        {selected && (
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => openEditForm(selected)}
          >
            <Pencil size={14} />
            Modifica connessione
          </button>
        )}
        {selected?.transport !== 'stdio' && selected?.auth === 'oauth' && (
          <button
            type="button"
            className="primary-button"
            disabled={disabled || busy}
            onClick={() => perform(authorize)}
          >
            <ExternalLink size={14} />
            {selected.authorized ? 'Rinnova accesso' : 'Accedi al servizio'}
          </button>
        )}
        {selected && confirmDeleteId !== selected.id && (
          <button
            type="button"
            className="studio-remove"
            aria-label={`Elimina connessione ${selected.name}`}
            disabled={disabled || busy}
            onClick={() => setConfirmDeleteId(selected.id)}
          >
            <Trash2 size={14} />
            Elimina connessione
          </button>
        )}
      </div>
      {selected && confirmDeleteId === selected.id && (
        <div className="integration-confirm" role="group" aria-label={`Conferma eliminazione ${selected.name}`}>
          <span>Eliminare «{selected.name}»?</span>
          <button
            type="button"
            className="studio-remove"
            disabled={disabled || busy}
            onClick={() => perform(removeSelected)}
          >
            <Trash2 size={14} />
            Conferma eliminazione
          </button>
          <button
            type="button"
            className="text-button"
            disabled={disabled || busy}
            onClick={() => setConfirmDeleteId(null)}
          >
            Annulla
          </button>
        </div>
      )}
      {selected && (
        <div className="mcp-selected-meta">
          <div className="mcp-selected-badges">
            <span className={`tag ${selected.transport === 'stdio' ? 'purple' : 'green'}`}>
              {selected.transport === 'stdio' ? 'Locale stdio' : 'HTTP'}
            </span>
            {selected.transport === 'stdio' && selected.has_env && (
              <span className="tag">Env cifrate</span>
            )}
          </div>
          <small className="integration-address">
            {selected.transport === 'stdio'
              ? `${selected.command ?? ''} ${formatStdioArgs(selected.args)}`.trim() +
                (selected.cwd ? ` (cwd: ${selected.cwd})` : '')
              : selected.url}
          </small>
          {selected.transport === 'stdio' && allowLocalExecution !== true && (
            <small role="note">
              Sottoprocessi MCP <code>stdio</code> disabilitati di default: avvia il server con{' '}
              <code>RAG_ALLOW_LOCAL_EXECUTION=1</code> per eseguire o ispezionare questa connessione.
            </small>
          )}
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy || (selected.transport !== 'stdio' && selected.auth === 'oauth' && !selected.authorized)}
            onClick={() =>
              perform(async () => {
                const result = await integrationApi<{ tools: Tool[] }>(
                  `/api/mcp/connections/${selected.id}/inspect`,
                  {},
                );
                setTools(result.tools);
                setNotice(`${result.tools.length} strumenti trovati.`);
              })
            }
          >
            {busy ? <LoaderCircle size={14} className="spin" /> : <Check size={14} />}
            Verifica strumenti MCP
          </button>
        </div>
      )}
      {tools.map(t => {
        const allowed = (value.allowed_tools ?? []) as string[];
        const available = value.allow_writes === true || t.annotations?.readOnlyHint === true;
        return (
          <label className="mcp-tool" key={t.name}>
            <input
              type="checkbox"
              aria-label={`Consenti ${t.name}`}
              disabled={disabled || !available}
              checked={
                (value.tools_selection !== 'selected' && !allowed.length) ||
                allowed.includes(t.name)
              }
              onChange={e => {
                const current =
                  allowed.length || value.tools_selection === 'selected'
                    ? allowed
                    : tools
                        .filter(item => value.allow_writes === true || item.annotations?.readOnlyHint === true)
                        .map(item => item.name);
                onChange('tools_selection', 'selected');
                onChange(
                  'allowed_tools',
                  e.target.checked
                    ? [...new Set([...current, t.name])]
                    : current.filter(n => n !== t.name),
                );
              }}
            />
            <strong>{t.name}</strong>
            <small>
              {t.annotations?.readOnlyHint
                ? 'Sola lettura'
                : 'Può modificare dati / permessi non dichiarati'}{' '}
              · {t.description}
            </small>
          </label>
        );
      })}
      <label className="studio-checkbox">
        <input
          type="checkbox"
          aria-label="Usa tutti gli strumenti permessi"
          disabled={disabled}
          checked={
            value.tools_selection !== 'selected' && !((value.allowed_tools ?? []) as string[]).length
          }
          onChange={e => {
            onChange('tools_selection', e.target.checked ? 'all' : 'selected');
            onChange('allowed_tools', []);
          }}
        />
        Usa tutti gli strumenti permessi
      </label>
      <label>
        Strumenti consentiti
        <StringListInput
          label="Strumenti MCP consentiti"
          disabled={disabled}
          placeholder="Nomi separati da virgola"
          value={(value.allowed_tools ?? []) as string[]}
          onChange={values => {
            onChange('tools_selection', 'selected');
            onChange('allowed_tools', values);
          }}
        />
      </label>
      {value.tools_selection === 'selected' && !((value.allowed_tools ?? []) as string[]).length && (
        <small>Nessuno strumento selezionato: l’agente non riceverà tool da questa connessione.</small>
      )}
      <label className="studio-checkbox">
        <input
          type="checkbox"
          disabled={disabled}
          checked={value.allow_writes === true}
          onChange={e => onChange('allow_writes', e.target.checked)}
        />
        Consenti anche strumenti che modificano dati
      </label>
      <small>All’inizio l’agente vede soltanto gli strumenti dichiarati di sola lettura dal server.</small>
      <h3 className="tool-section-heading">Aggiungi un servizio</h3>
      <div className="mcp-provider-grid">
        {catalog.map(provider => (
          <button
            type="button"
            key={provider.id}
            disabled={disabled || busy}
            className="mcp-provider-card"
            onClick={() => {
              setEditingId(null);
              setEnvTouched(false);
              setTokenTouched(false);
              setClientSecretTouched(false);
              setForm({
                ...EMPTY_FORM,
                transport: 'http',
                name: provider.name,
                provider: provider.id,
                url: provider.url,
                auth: provider.auth,
                scope: provider.scope,
              });
              setFormOpen(true);
            }}
          >
            <strong>{provider.name}</strong>
            <small>{provider.description}</small>
            <span>
              <Plus size={13} />
              Collega
            </span>
          </button>
        ))}
      </div>
      <div className="integration-actions">
        <button
          type="button"
          className="text-button"
          disabled={disabled || busy}
          onClick={() => openNewForm('http')}
        >
          <Plus size={14} />
          Server MCP HTTP personalizzato
        </button>
        <button
          type="button"
          className="text-button"
          disabled={disabled || busy}
          onClick={() => openNewForm('stdio')}
        >
          <Terminal size={14} />
          Server MCP locale stdio
        </button>
      </div>
      {formOpen && (
        <div className="mcp-connection-form">
          <div className="mcp-transport-toggle" role="radiogroup" aria-label="Trasporto MCP">
            <button
              type="button"
              role="radio"
              aria-checked={form.transport === 'http'}
              className={`picker-chip ${form.transport === 'http' ? 'active' : ''}`}
              disabled={disabled || busy}
              onClick={() => setForm(v => ({ ...v, transport: 'http' }))}
            >
              HTTP
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={form.transport === 'stdio'}
              className={`picker-chip ${form.transport === 'stdio' ? 'active' : ''}`}
              disabled={disabled || busy}
              onClick={() => setForm(v => ({ ...v, transport: 'stdio', auth: 'bearer' }))}
            >
              Locale stdio
            </button>
          </div>
          {field('name', 'Nome connessione MCP')}
          {form.transport === 'stdio' ? (
            <>
              {field('command', 'Comando MCP stdio', 'text', 'python3, npx, uvx…')}
              {field(
                'argsText',
                'Argomenti comando',
                'text',
                '-m mio_server_mcp --readonly',
              )}
              <small>
                Separa gli argomenti con spazi (usa le virgolette per valori con spazi).
              </small>
              {field('cwd', 'Directory di lavoro (opzionale)', 'text', '/percorso/progetto')}
              <label>
                Variabili ambiente (JSON)
                <textarea
                  aria-label="Variabili ambiente MCP (JSON)"
                  rows={4}
                  spellCheck={false}
                  disabled={disabled || busy}
                  placeholder={
                    editingId && selected?.has_env
                      ? '{"NUOVA_VAR": "..."} (lascia {} non modificato per mantenere)'
                      : '{"API_KEY": "..."}'
                  }
                  value={form.envText}
                  onChange={e => {
                    setEnvTouched(true);
                    setForm(v => ({ ...v, envText: e.target.value }));
                  }}
                />
              </label>
              <small>
                {allowLocalExecution === true
                  ? 'Esecuzione locale stdio abilitata sul server (RAG_ALLOW_LOCAL_EXECUTION=1). '
                  : 'Esecuzione locale stdio disabilitata di default: avvia il server con RAG_ALLOW_LOCAL_EXECUTION=1 per abilitarla. '}
                Le variabili ambiente sono cifrate in SecretStore.
              </small>
            </>
          ) : (
            <>
              {field('url', 'Endpoint MCP')}
              <label>
                Accesso
                <select
                  aria-label="Accesso MCP"
                  disabled={disabled || busy}
                  value={form.auth}
                  onChange={e => setForm(v => ({ ...v, auth: e.target.value }))}
                >
                  <option value="bearer">Token Bearer / nessuna autenticazione</option>
                  <option value="oauth">Accedi con OAuth</option>
                </select>
              </label>
              {form.auth === 'bearer' ? (
                field(
                  'token',
                  'Token MCP',
                  'password',
                  editingId && selected?.has_token ? 'Token salvato · vuoto per mantenere' : '',
                  () => setTokenTouched(true),
                )
              ) : (
                <>
                  {field('client_id', 'Client ID OAuth (se richiesto)')}
                  {field('client_secret', 'Client secret OAuth (se richiesto)', 'password', '', () =>
                    setClientSecretTouched(true),
                  )}
                  {field('scope', 'Permessi OAuth')}
                  <small>
                    Redirect da registrare nel servizio: {window.location.origin}/api/mcp/oauth/callback.
                    Se il servizio permette la registrazione automatica, lascia vuoto il Client ID.
                  </small>
                </>
              )}
            </>
          )}
          <label>
            Protocollo
            <select
              aria-label="Protocollo MCP"
              disabled={disabled || busy}
              value={form.protocol}
              onChange={e => setForm(v => ({ ...v, protocol: e.target.value }))}
            >
              <option value="2025-11-25">Automatico · negoziazione compatibile</option>
              <option value="2025-06-18">2025-06-18</option>
              <option value="2025-03-26">2025-03-26</option>
              {form.transport === 'http' && (
                <option value="2026-07-28">2026-07-28 · senza sessione</option>
              )}
            </select>
          </label>
          {form.transport === 'http' && catalog.find(p => p.id === form.provider) && (
            <a
              className="text-button"
              href={catalog.find(p => p.id === form.provider)!.docs}
              target="_blank"
              rel="noreferrer"
            >
              Istruzioni del servizio
              <ExternalLink size={13} />
            </a>
          )}
          <div className="integration-actions">
            <button
              type="button"
              className="primary-button"
              disabled={disabled || busy || !canSave}
              onClick={() => perform(saveConnectionForm)}
            >
              <Plus size={14} />
              {editingId ? 'Salva modifiche' : 'Salva e seleziona connessione'}
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setFormOpen(false);
                setEditingId(null);
              }}
            >
              Chiudi
            </button>
          </div>
          <small>
            Credenziali cifrate nel tuo workspace. Il grafo contiene solo il riferimento alla connessione.
          </small>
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
