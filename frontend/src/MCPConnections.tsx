import { useEffect, useState } from 'react';
import { Check, ExternalLink, LoaderCircle, Pencil, Plus, RefreshCw, Terminal, Trash2 } from 'lucide-react';
import { api as integrationApi } from './api';
import { StringListInput } from './StringListInput';
import { formatStdioArgs, parseEnvJson, parseStdioArgs } from './toolHelpers';
import { useUIPreferences } from './uiPreferences';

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
  allowLocalExecution,
  mode = 'node',
}: {
  value: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
  onRegistryChange?: () => void;
  allowLocalExecution?: boolean;
  mode?: 'node' | 'registry';
}) {
  const { locale, tr } = useUIPreferences();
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
      integrationApi<Provider[]>(`/api/mcp/catalog?locale=${locale}`),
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
  }, [locale]);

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
        payload.env = parseEnvJson(form.envText, locale);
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
        ? tr(
            `Connessione MCP locale stdio «${saved.name}» salvata. Verifica gli strumenti disponibili.`,
            `Local stdio MCP connection «${saved.name}» saved. Inspect available tools.`,
          )
        : saved.auth === 'oauth'
          ? tr('Connessione salvata. Ora accedi al servizio.', 'Connection saved. Now sign in to the service.')
          : tr('Connessione selezionata. Verifica gli strumenti disponibili.', 'Connection selected. Inspect available tools.'),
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
    setNotice(tr(`Connessione «${removed.name}» eliminata.`, `Connection «${removed.name}» deleted.`));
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
      setNotice(tr('Completa l’accesso nella finestra del servizio, poi torna qui.', 'Complete sign-in in the service window, then return here.'));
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
        <strong>{tr('Le tue connessioni', 'Your connections')}</strong>
        <p>
          {tr(
            'Salva un servizio MCP HTTP o locale stdio nel tuo workspace, autorizzalo e scegli quali strumenti può usare l’agente.',
            'Save an HTTP or local stdio MCP service to your workspace, authorize it, and choose which tools the agent may use.',
          )}
        </p>
      </div>
      <label>
        {tr('Connessione MCP', 'MCP connection')}
        <select
          aria-label={tr('Connessione MCP', 'MCP connection')}
          disabled={disabled || busy}
          value={String(value.connection_id ?? '')}
          onChange={e => onChange('connection_id', e.target.value || null)}
        >
          <option value="">
            {connections.length ? tr('Scegli una connessione…', 'Choose a connection…') : tr('Aggiungi un servizio qui sotto', 'Add a service below')}
          </option>
          {!!value.connection_id && !selected && (
            <option value={String(value.connection_id)}>{tr('Connessione assente in questo workspace', 'Connection missing in this workspace')}</option>
          )}
          {connections.map(c => (
            <option key={c.id} value={c.id}>
              {c.name} · {c.transport === 'stdio' ? 'stdio' : 'HTTP'}
              {c.auth === 'oauth' && !c.authorized ? tr(' · accesso da completare', ' · sign-in required') : ''}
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
          {tr('Aggiorna connessioni', 'Refresh connections')}
        </button>
        {selected && (
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => openEditForm(selected)}
          >
            <Pencil size={14} />
            {tr('Modifica connessione', 'Edit connection')}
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
            {selected.authorized ? tr('Rinnova accesso', 'Refresh sign-in') : tr('Accedi al servizio', 'Sign in to service')}
          </button>
        )}
        {selected && confirmDeleteId !== selected.id && (
          <button
            type="button"
            className="studio-remove"
            aria-label={tr(`Elimina connessione ${selected.name}`, `Delete connection ${selected.name}`)}
            disabled={disabled || busy}
            onClick={() => setConfirmDeleteId(selected.id)}
          >
            <Trash2 size={14} />
            {tr('Elimina connessione', 'Delete connection')}
          </button>
        )}
      </div>
      {selected && confirmDeleteId === selected.id && (
        <div className="integration-confirm" role="group" aria-label={tr(`Conferma eliminazione ${selected.name}`, `Confirm delete ${selected.name}`)}>
          <span>{tr(`Eliminare «${selected.name}»?`, `Delete «${selected.name}»?`)}</span>
          <button
            type="button"
            className="studio-remove"
            disabled={disabled || busy}
            onClick={() => perform(removeSelected)}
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
      {selected && (
        <div className="mcp-selected-meta">
          <div className="mcp-selected-badges">
            <span className={`tag ${selected.transport === 'stdio' ? 'purple' : 'green'}`}>
              {selected.transport === 'stdio' ? tr('Locale stdio', 'Local stdio') : 'HTTP'}
            </span>
            {selected.transport === 'stdio' && selected.has_env && (
              <span className="tag">{tr('Env cifrate', 'Encrypted env')}</span>
            )}
          </div>
          <small className="integration-address">
            {selected.transport === 'stdio'
              ? `${selected.command ?? ''} ${formatStdioArgs(selected.args)}`.trim() +
                (selected.cwd ? ` (cwd: ${selected.cwd})` : '')
              : selected.url}
          </small>
          {selected.transport === 'stdio' && allowLocalExecution === false && (
            <small role="note">
              {tr(
                'Sottoprocessi MCP stdio disabilitati di default: avvia il server con RAG_ALLOW_LOCAL_EXECUTION=1 per eseguire o ispezionare questa connessione.',
                'MCP stdio subprocesses are disabled by default: start the server with RAG_ALLOW_LOCAL_EXECUTION=1 to run or inspect.',
              )}
            </small>
          )}
          <button
            type="button"
            className="secondary-button"
            disabled={
              disabled ||
              busy ||
              (selected.transport === 'stdio' && allowLocalExecution === false) ||
              (selected.transport !== 'stdio' && selected.auth === 'oauth' && !selected.authorized)
            }
            onClick={() =>
              perform(async () => {
                const result = await integrationApi<{ tools: Tool[] }>(
                  `/api/mcp/connections/${selected.id}/inspect`,
                  {},
                );
                setTools(result.tools);
                setNotice(tr(`${result.tools.length} strumenti trovati.`, `${result.tools.length} tools found.`));
              })
            }
          >
            {busy ? <LoaderCircle size={14} className="spin" /> : <Check size={14} />}
            {tr('Verifica strumenti MCP', 'Inspect MCP tools')}
          </button>
        </div>
      )}
      {mode !== 'registry' && tools.map(t => {
        const allowed = (value.allowed_tools ?? []) as string[];
        const available = value.allow_writes === true || t.annotations?.readOnlyHint === true;
        return (
          <label className="mcp-tool" key={t.name}>
            <input
              type="checkbox"
              aria-label={tr(`Consenti ${t.name}`, `Allow ${t.name}`)}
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
                ? tr('Sola lettura', 'Read-only')
                : tr('Può modificare dati / permessi non dichiarati', 'May modify data / undeclared permissions')}{' '}
              · {t.description}
            </small>
          </label>
        );
      })}
      {mode === 'registry' && tools.length > 0 && (
        <div className="mcp-tool-list-readonly" role="list">
          {tools.map(t => (
            <div className="mcp-tool" key={t.name} role="listitem">
              <strong>{t.name}</strong>
              <small>
                {t.annotations?.readOnlyHint
                  ? tr('Sola lettura', 'Read-only')
                  : tr('Può modificare dati / permessi non dichiarati', 'May modify data / undeclared permissions')}{' '}
                · {t.description}
              </small>
            </div>
          ))}
        </div>
      )}
      {mode !== 'registry' && (
        <>
          <label className="studio-checkbox">
            <input
              type="checkbox"
              aria-label={tr('Usa tutti gli strumenti permessi', 'Use all allowed tools')}
              disabled={disabled}
              checked={
                value.tools_selection !== 'selected' && !((value.allowed_tools ?? []) as string[]).length
              }
              onChange={e => {
                onChange('tools_selection', e.target.checked ? 'all' : 'selected');
                onChange('allowed_tools', []);
              }}
            />
            {tr('Usa tutti gli strumenti permessi', 'Use all allowed tools')}
          </label>
          <label>
            {tr('Strumenti consentiti', 'Allowed tools')}
            <StringListInput
              label={tr('Strumenti MCP consentiti', 'Allowed MCP tools')}
              disabled={disabled}
              placeholder={tr('Nomi separati da virgola', 'Comma-separated names')}
              value={(value.allowed_tools ?? []) as string[]}
              onChange={values => {
                onChange('tools_selection', 'selected');
                onChange('allowed_tools', values);
              }}
            />
          </label>
          {value.tools_selection === 'selected' && !((value.allowed_tools ?? []) as string[]).length && (
            <small>{tr('Nessuno strumento selezionato: l’agente non riceverà tool da questa connessione.', 'No tools selected: the agent will receive no tools from this connection.')}</small>
          )}
          <label className="studio-checkbox">
            <input
              type="checkbox"
              disabled={disabled}
              checked={value.allow_writes === true}
              onChange={e => onChange('allow_writes', e.target.checked)}
            />
            {tr('Consenti anche strumenti che modificano dati', 'Allow tools that modify data')}
          </label>
          <small>{tr('All’inizio l’agente vede soltanto gli strumenti dichiarati di sola lettura dal server.', 'By default the agent sees only tools declared read-only by the server.')}</small>
        </>
      )}
      <h3 className="tool-section-heading">{tr('Aggiungi un servizio', 'Add a service')}</h3>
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
              {tr('Collega', 'Connect')}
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
          {tr('Server MCP HTTP personalizzato', 'Custom HTTP MCP server')}
        </button>
        <button
          type="button"
          className="text-button"
          disabled={disabled || busy}
          onClick={() => openNewForm('stdio')}
        >
          <Terminal size={14} />
          {tr('Server MCP locale stdio', 'Local stdio MCP server')}
        </button>
      </div>
      {formOpen && (
        <div className="mcp-connection-form">
          <div className="mcp-transport-toggle" role="radiogroup" aria-label={tr('Trasporto MCP', 'MCP transport')}>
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
              {tr('Locale stdio', 'Local stdio')}
            </button>
          </div>
          {field('name', tr('Nome connessione MCP', 'MCP connection name'))}
          {form.transport === 'stdio' ? (
            <>
              {field('command', tr('Comando MCP stdio', 'MCP stdio command'), 'text', 'python3, npx, uvx…')}
              {field(
                'argsText',
                tr('Argomenti comando', 'Command arguments'),
                'text',
                '-m my_mcp_server --readonly',
              )}
              <small>
                {tr('Separa gli argomenti con spazi (usa le virgolette per valori con spazi).', 'Separate arguments with spaces (use quotes for values with spaces).')}
              </small>
              {field('cwd', tr('Directory di lavoro (opzionale)', 'Working directory (optional)'), 'text', '/path/to/project')}
              <label>
                {tr('Variabili ambiente (JSON)', 'Environment variables (JSON)')}
                <textarea
                  aria-label={tr('Variabili ambiente MCP (JSON)', 'MCP environment variables (JSON)')}
                  rows={4}
                  spellCheck={false}
                  disabled={disabled || busy}
                  placeholder={
                    editingId && selected?.has_env
                      ? tr(
                          '{"NUOVA_VAR": "..."} (lascia {} per mantenere)',
                          '{"NEW_VAR": "..."} (leave {} unchanged to keep)',
                        )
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
                  ? tr('Esecuzione locale stdio abilitata sul server (RAG_ALLOW_LOCAL_EXECUTION=1). ', 'Local stdio execution enabled on server (RAG_ALLOW_LOCAL_EXECUTION=1). ')
                  : tr('Esecuzione locale stdio disabilitata di default: avvia il server con RAG_ALLOW_LOCAL_EXECUTION=1 per abilitarla. ', 'Local stdio execution is disabled by default: start server with RAG_ALLOW_LOCAL_EXECUTION=1 to enable. ')}
                {tr('Le variabili ambiente sono cifrate in SecretStore.', 'Environment variables are encrypted in SecretStore.')}
              </small>
            </>
          ) : (
            <>
              {field('url', 'Endpoint MCP')}
              <label>
                {tr('Accesso', 'Authentication')}
                <select
                  aria-label={tr('Accesso MCP', 'MCP authentication')}
                  disabled={disabled || busy}
                  value={form.auth}
                  onChange={e => setForm(v => ({ ...v, auth: e.target.value }))}
                >
                  <option value="bearer">{tr('Token Bearer / nessuna autenticazione', 'Bearer token / no auth')}</option>
                  <option value="oauth">{tr('Accedi con OAuth', 'Sign in with OAuth')}</option>
                </select>
              </label>
              {form.auth === 'bearer' ? (
                field(
                  'token',
                  'Token MCP',
                  'password',
                  editingId && selected?.has_token ? tr('Token salvato · vuoto per mantenere', 'Saved token · leave blank to keep') : '',
                  () => setTokenTouched(true),
                )
              ) : (
                <>
                  {field('client_id', tr('Client ID OAuth (se richiesto)', 'OAuth Client ID (if required)'))}
                  {field('client_secret', tr('Client secret OAuth (se richiesto)', 'OAuth Client Secret (if required)'), 'password', '', () =>
                    setClientSecretTouched(true),
                  )}
                  {field('scope', tr('Permessi OAuth', 'OAuth scopes'))}
                  <small>
                    {tr(
                      `Redirect da registrare nel servizio: ${window.location.origin}/api/mcp/oauth/callback. Se il servizio permette la registrazione automatica, lascia vuoto il Client ID.`,
                      `Redirect URI to register: ${window.location.origin}/api/mcp/oauth/callback. Leave Client ID blank if dynamic client registration is supported.`,
                    )}
                  </small>
                </>
              )}
            </>
          )}
          <label>
            {tr('Protocollo', 'Protocol')}
            <select
              aria-label={tr('Protocollo MCP', 'MCP protocol')}
              disabled={disabled || busy}
              value={form.protocol}
              onChange={e => setForm(v => ({ ...v, protocol: e.target.value }))}
            >
              <option value="2025-11-25">{tr('Automatico · negoziazione compatibile', 'Auto · compatible negotiation')}</option>
              <option value="2025-06-18">2025-06-18</option>
              <option value="2025-03-26">2025-03-26</option>
              {form.transport === 'http' && (
                <option value="2026-07-28">{tr('2026-07-28 · senza sessione', '2026-07-28 · stateless')}</option>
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
              {tr('Istruzioni del servizio', 'Service documentation')}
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
              {editingId
                ? tr('Salva modifiche', 'Save changes')
                : mode === 'registry'
                  ? tr('Salva connessione', 'Save connection')
                  : tr('Salva e seleziona connessione', 'Save & select connection')}
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setFormOpen(false);
                setEditingId(null);
              }}
            >
              {tr('Chiudi', 'Close')}
            </button>
          </div>
          <small>
            {tr(
              'Credenziali cifrate nel tuo workspace. Il grafo contiene solo il riferimento alla connessione.',
              'Credentials are encrypted in your workspace. The Flowgraph stores only the connection reference.',
            )}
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
