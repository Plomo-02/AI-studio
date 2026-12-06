import { useEffect, useMemo, useState } from 'react';
import { Bot, Check, Cpu, LogOut, Plus, RefreshCw, Save, Trash2, UserCheck, Wrench } from 'lucide-react';
import { api } from './api';
import type { Account } from './AccountGate';
import { MCPConnections } from './MCPConnections';
import { invalidateProviderCache } from './ProviderOverrideField';
import { ProviderProfilesPanel } from './ProviderProfilesPanel';
import { PythonToolsPanel } from './PythonToolsPanel';
import { SearchablePicker, type PickerItem } from './SearchablePicker';
import { SkillsPanel } from './SkillsPanel';
import { useUIPreferences } from './uiPreferences';

type Config = Record<string, unknown>;
type Model = {
  recommended_dimensions?: number;
  id: string;
  kind: string;
  input_modalities: string[];
  context_length: number | null;
};
type DecisionConnection = { id: string; name: string; provider: string; url?: string };

export function SetupPanel({
  account,
  onChanged,
  locked,
  onBusy,
  onLogout,
  advisorBetaEnabled,
  onToggleAdvisorBeta,
  allowLocalExecution,
}: {
  account: Account | null;
  onChanged: () => Promise<void>;
  locked: boolean;
  onBusy: (v: boolean) => void;
  onLogout: () => void;
  advisorBetaEnabled: boolean;
  onToggleAdvisorBeta: (enabled: boolean) => void;
  allowLocalExecution?: boolean;
}) {
  const { tr } = useUIPreferences();
  const [user, setUser] = useState(account);
  const [config, setConfig] = useState<Config>(account?.settings ?? {});
  const [secret, setSecret] = useState('');
  const [persist, setPersist] = useState(true);
  const [keyAction, setKeyAction] = useState('keep');
  const [models, setModels] = useState<Model[]>([]);
  const [catalogStatus, setCatalogStatus] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState('');
  const [activeTab, setActiveTab] = useState<'providers' | 'tools' | 'account'>('providers');
  const [catalogTarget, setCatalogTarget] = useState<'model' | 'vision_model' | 'embedding'>('model');

  // Centralized MCP preview state for SetupPanel management
  const [mcpSelection, setMcpSelection] = useState<Record<string, unknown>>({});

  // Centralized Jev/Laya decision connections state
  const [decisionConnections, setDecisionConnections] = useState<DecisionConnection[]>([]);
  const [decisionFormOpen, setDecisionFormOpen] = useState(false);
  const [decisionProvider, setDecisionProvider] = useState<'jev' | 'laya'>('jev');
  const [decisionName, setDecisionName] = useState('');
  const [decisionUrl, setDecisionUrl] = useState('');
  const [decisionToken, setDecisionToken] = useState('');
  const [confirmDeleteDecisionId, setConfirmDeleteDecisionId] = useState<string | null>(null);

  const disabled = locked || !!busy;
  const embedding = (config.embedding ?? {}) as Config;

  async function loadDecisionConnections() {
    const rows = await api<DecisionConnection[]>('/api/decisions/connections');
    setDecisionConnections(rows);
  }

  useEffect(() => {
    if (account) {
      api<Account>('/api/account')
        .then(next => {
          setUser(next);
          setConfig(next.settings);
        })
        .catch(e => setError(e instanceof Error ? e.message : 'Errore caricamento account'));
    }
    loadDecisionConnections().catch(e =>
      setError(e instanceof Error ? e.message : 'Errore caricamento connessioni decisionali'),
    );
  }, []);

  async function action(name: string, fn: () => Promise<void>) {
    setBusy(name);
    onBusy(true);
    setError('');
    setMessage('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Operazione non completata.');
    } finally {
      setBusy('');
      onBusy(false);
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    await action('Salvataggio', async () => {
      const next = await api<Account>('/api/account/settings', {
        settings: config,
        key_action: secret ? 'replace' : keyAction,
        api_key: secret,
        persist_key: persist,
      });
      setSecret('');
      setKeyAction('keep');
      setUser(next);
      setConfig(next.settings);
      setMessage('Configurazione personale salvata. Nessuna chiamata ai modelli.');
      await onChanged();
    });
  }

  async function createDecisionConnection() {
    await action('Connessione decisionale', async () => {
      const created = await api<DecisionConnection>('/api/decisions/connections', {
        name: decisionName.trim() || decisionProvider,
        provider: decisionProvider,
        url:
          decisionUrl.trim() ||
          (decisionProvider === 'jev'
            ? 'https://api.typesafe.ai/v1/systemone'
            : 'http://127.0.0.1:8001/v1/systemone'),
        token: decisionToken,
      });
      await loadDecisionConnections();
      setDecisionName('');
      setDecisionUrl('');
      setDecisionToken('');
      setDecisionFormOpen(false);
      setMessage(`Connessione ${created.provider.toUpperCase()} «${created.name}» salvata.`);
    });
  }

  async function deleteDecisionConnection(conn: DecisionConnection) {
    await action('Eliminazione connessione', async () => {
      await api.delete<{ deleted: boolean }>(`/api/decisions/connections/${conn.id}`);
      setDecisionConnections(previous => previous.filter(item => item.id !== conn.id));
      setConfirmDeleteDecisionId(null);
      setMessage(`Connessione «${conn.name}» eliminata.`);
    });
  }

  const select = (
    target: Config,
    change: (key: string, value: unknown) => void,
    key: string,
    label: string,
    choices: Record<string, string>,
  ) => (
    <label>
      {label}
      <select
        aria-label={label}
        disabled={disabled}
        value={String(target[key] ?? '')}
        onChange={e => change(key, e.target.value)}
      >
        {Object.entries(choices).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );

  const n = (
    target: Config,
    change: (key: string, value: unknown) => void,
    key: string,
    label: string,
    min: number,
    max: number,
    step = 1,
  ) => (
    <label>
      {label}
      <input
        aria-label={label}
        disabled={disabled}
        type="number"
        min={min}
        max={max}
        step={step}
        value={Number(target[key] ?? min)}
        onChange={e => change(key, Number(e.target.value))}
      />
    </label>
  );

  function modelField(key: string, label: string, vision = false) {
    return (
      <label>
        {label}
        <input
          aria-label={label}
          disabled={disabled}
          list={vision ? 'vision-models' : 'chat-models'}
          value={String(config[key] ?? '')}
          onChange={e => setConfig(c => ({ ...c, [key]: e.target.value }))}
        />
      </label>
    );
  }

  const modelPickerItems = useMemo<PickerItem[]>(
    () =>
      models.map(m => {
        const isEmbedding = m.kind === 'embedding';
        const hasImage = m.input_modalities.includes('image');
        return {
          id: m.id,
          label: m.id,
          category: isEmbedding ? 'embedding' : hasImage ? 'vision' : 'chat',
          categoryLabel: isEmbedding ? 'Embedding' : hasImage ? 'Vision' : 'Chat',
          badge: isEmbedding ? 'Embedding' : hasImage ? 'Vision' : 'Chat',
          badgeTone: isEmbedding ? 'purple' : hasImage ? 'green' : 'default',
          meta: [
            m.recommended_dimensions ? `${m.recommended_dimensions} dim` : null,
            m.context_length ? `${m.context_length.toLocaleString('it-IT')} ctx` : null,
          ]
            .filter(Boolean)
            .join(' · '),
          keywords: [m.kind, ...m.input_modalities],
        };
      }),
    [models],
  );

  return (
    <div className="setup-page">
      {error && (
        <p role="alert" className="setup-error">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="setup-success">
          <Check size={15} />
          {message}
        </p>
      )}

      <div className="setup-tabs" role="tablist" aria-label={tr('Categorie impostazioni', 'Settings categories')}>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'providers'}
          className={`setup-tab ${activeTab === 'providers' ? 'active' : ''}`}
          onClick={() => setActiveTab('providers')}
        >
          <Cpu size={14} />
          {tr('Provider AI & Modelli', 'AI Providers & Models')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'tools'}
          className={`setup-tab ${activeTab === 'tools' ? 'active' : ''}`}
          onClick={() => setActiveTab('tools')}
        >
          <Wrench size={14} />
          {tr('Strumenti & Skill', 'Tools & Skills')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'account'}
          className={`setup-tab ${activeTab === 'account' ? 'active' : ''}`}
          onClick={() => setActiveTab('account')}
        >
          <UserCheck size={14} />
          {tr('Account & Beta', 'Account & Beta')}
        </button>
      </div>

      {activeTab === 'providers' && (
      <>
      <ProviderProfilesPanel
        disabled={disabled}
        onChanged={async () => {
          invalidateProviderCache();
          await onChanged();
        }}
      />
      <form className="panel setup-card" onSubmit={save}>
        <div className="setup-heading">
          <div>
            <span className="eyebrow">{tr('01 / PROVIDER AI E MODELLI', '01 / AI PROVIDERS & MODELS')}</span>
            <h2>{tr('I tuoi modelli e credenziali.', 'Your models & credentials.')}</h2>
            <p>
              {user
                ? `${tr('Account', 'Account')}: ${user.username}. ${tr('Dati e chiave separati dagli altri utenti.', 'Data and keys isolated per account.')}`
                : tr('Avvia con raglab serve per abilitare gli account personali.', 'Run with raglab serve to enable personal accounts.')}
            </p>
          </div>
        </div>
        <fieldset disabled={disabled || !account}>
          <div className="setup-grid">
            <label>
              {tr('Chiave API OpenRouter', 'OpenRouter API Key')}
              <input
                aria-label="Chiave API OpenRouter"
                type="password"
                autoComplete="new-password"
                value={secret}
                placeholder={
                  user?.key_configured
                    ? tr('Chiave configurata · inserisci solo per sostituirla', 'Key configured · enter only to replace')
                    : 'sk-or-…'
                }
                onChange={e => setSecret(e.target.value)}
              />
              <small>
                {user?.key_configured
                  ? user.key_persisted
                    ? tr('Salvata cifrata sul server', 'Stored encrypted on server')
                    : tr('Disponibile fino al riavvio del server', 'Active until server restart')
                  : tr('Nessuna chiave personale configurata', 'No personal key configured')}
              </small>
            </label>
            <label className="setup-check">
              <input
                type="checkbox"
                checked={persist}
                onChange={e => setPersist(e.target.checked)}
              />
              {tr('Conserva cifrata sul server la nuova chiave', 'Keep new key encrypted on server')}
            </label>
            {user?.key_configured && (
              <label className="setup-check">
                <input
                  type="checkbox"
                  checked={keyAction === 'remove'}
                  onChange={e => setKeyAction(e.target.checked ? 'remove' : 'keep')}
                />
                {tr('Rimuovi la chiave al salvataggio', 'Remove key on save')}
              </label>
            )}
            {modelField('model', tr('Modello generativo predefinito', 'Default generation model'))}
            {modelField('vision_model', tr('Modello immagini e OCR predefinito', 'Default vision & OCR model'), true)}
          </div>
          <details className="advanced-drawer">
            <summary>{tr('Opzioni avanzate modelli ed embedding', 'Advanced model & embedding options')}</summary>
            <div className="setup-grid">
              <label>
                Provider generativi ammessi
                <input
                  aria-label="Provider generativi ammessi"
                  value={String(config.providers ?? '')}
                  placeholder="Vuoto: instradamento OpenRouter"
                  onChange={e => setConfig(c => ({ ...c, providers: e.target.value }))}
                />
              </label>
              {select(
                config,
                (k, v) => setConfig(c => ({ ...c, [k]: v })),
                'reasoning',
                'Reasoning dei modelli',
                {
                  default: 'Default del modello',
                  false: 'Disattivato',
                  true: 'Attivato',
                },
              )}
              {n(
                config,
                (k, v) => setConfig(c => ({ ...c, [k]: v })),
                'output_tokens',
                'Token massimi risposta',
                128,
                8192,
              )}
              {n(
                config,
                (k, v) => setConfig(c => ({ ...c, [k]: v })),
                'total_tokens',
                'Budget input e output generativo',
                2000,
                500000,
              )}
              <label>
                Modello embedding
                <input
                  aria-label="Modello embedding"
                  list="embedding-models"
                  value={String(embedding.model ?? '')}
                  onChange={e => {
                    const model = e.target.value;
                    setConfig(c => ({
                      ...c,
                      embedding: {
                        ...embedding,
                        model,
                        dimensions:
                          models.find(m => m.kind === 'embedding' && m.id === model)
                            ?.recommended_dimensions ?? embedding.dimensions,
                        provider: '',
                        query_template: '{}',
                        cache_revision: 'user-v1',
                        price_per_million_snapshot: null,
                        price_date: 'non configurato',
                      },
                    }));
                  }}
                />
              </label>
              {n(
                embedding,
                (k, v) => setConfig(c => ({ ...c, embedding: { ...embedding, [k]: v } })),
                'dimensions',
                'Dimensioni embedding',
                1,
                65536,
              )}
              <label>
                Provider embedding
                <input
                  aria-label="Provider embedding"
                  value={String(embedding.provider ?? '')}
                  placeholder="Vuoto: instradamento OpenRouter"
                  onChange={e =>
                    setConfig(c => ({ ...c, embedding: { ...embedding, provider: e.target.value } }))
                  }
                />
              </label>
              {select(
                embedding,
                (k, v) => setConfig(c => ({ ...c, embedding: { ...embedding, [k]: v } })),
                'multimodal_mode',
                'Input embedding delle figure',
                {
                  text: 'Descrizione testuale',
                  image: 'Immagine · modello multimodale',
                  joint: 'Immagine + descrizione · modello multimodale',
                },
              )}
              <label>
                Template domanda embedding
                <input
                  aria-label="Template domanda embedding"
                  value={String(embedding.query_template ?? '{}')}
                  onChange={e =>
                    setConfig(c => ({
                      ...c,
                      embedding: { ...embedding, query_template: e.target.value },
                    }))
                  }
                />
                <small>
                  Un solo segnaposto {'{}'}. Usa le istruzioni richieste dal modello scelto.
                </small>
              </label>
              <label className="setup-check">
                <input
                  type="checkbox"
                  checked={Boolean(embedding.send_dimensions)}
                  onChange={e =>
                    setConfig(c => ({
                      ...c,
                      embedding: { ...embedding, send_dimensions: e.target.checked },
                    }))
                  }
                />
                Invia il parametro dimensions · solo se supportato
              </label>
            </div>
            <p>
              Il cambio di modello o dimensioni richiede un indice vettoriale compatibile. I vettori
              dei modelli diversi restano separati. Gli input immagine richiedono un modello che
              accetti immagini: il catalogo li segnala.
            </p>
          </details>
          <div className="setup-actions">
            <button className="primary-button" disabled={disabled || !account}>
              <Save size={15} />
              {tr('Salva configurazione', 'Save configuration')}
            </button>
            {user?.local_key_available && (
              <button
                className="secondary-button"
                type="button"
                disabled={disabled}
                onClick={() =>
                  action(tr('Importazione chiave', 'Import key'), async () => {
                    const next = await api<Account>('/api/account/import-local-key', {});
                    setUser(next);
                    setMessage(tr('Chiave locale associata al tuo account e salvata cifrata.', 'Local key attached and encrypted for your account.'));
                    await onChanged();
                  })
                }
              >
                {tr('Usa la chiave locale già configurata', 'Use existing local key')}
              </button>
            )}
            <button
              type="button"
              className="secondary-button"
              disabled={disabled}
              onClick={() =>
                action(tr('Catalogo', 'Catalog'), async () => {
                  const result = await api<{ models: Model[] }>('/api/models/catalog');
                  setModels(result.models);
                  setCatalogStatus(
                    tr(
                      `${result.models.length} modelli nel catalogo OpenRouter. Nessuna inferenza.`,
                      `${result.models.length} models in OpenRouter catalog. Zero inference calls.`,
                    ),
                  );
                })
              }
            >
              {tr('Carica catalogo OpenRouter', 'Load OpenRouter catalog')}
            </button>
          </div>
          {catalogStatus && <p>{catalogStatus}</p>}
          {models.length > 0 && (
            <details className="advanced-drawer" open>
              <summary>Cerca e assegna modello dal catalogo ({models.length})</summary>
              <div className="compact-filter-bar">
                <label>
                  Applica selezione a
                  <select
                    aria-label="Ruolo modello catalogo"
                    value={catalogTarget}
                    onChange={e => setCatalogTarget(e.target.value as typeof catalogTarget)}
                  >
                    <option value="model">Modello generativo predefinito</option>
                    <option value="vision_model">Modello immagini e OCR</option>
                    <option value="embedding">Modello embedding</option>
                  </select>
                </label>
              </div>
              <SearchablePicker
                compact
                items={modelPickerItems}
                selectedIds={[
                  catalogTarget === 'embedding'
                    ? String(embedding.model ?? '')
                    : String(config[catalogTarget] ?? ''),
                ]}
                disabled={disabled}
                ariaLabel="Catalogo modelli"
                searchPlaceholder="Cerca modello (es. qwen, claude, vision, embed)…"
                categoryOrder={['chat', 'vision', 'embedding']}
                onSelect={id => {
                  if (catalogTarget === 'embedding') {
                    const found = models.find(m => m.id === id);
                    setConfig(c => ({
                      ...c,
                      embedding: {
                        ...embedding,
                        model: id,
                        dimensions: found?.recommended_dimensions ?? embedding.dimensions,
                      },
                    }));
                  } else {
                    setConfig(c => ({ ...c, [catalogTarget]: id }));
                  }
                }}
              />
            </details>
          )}
          <datalist id="chat-models">
            {models
              .filter(m => m.kind === 'chat')
              .map(m => (
                <option key={m.id} value={m.id} />
              ))}
          </datalist>
          <datalist id="vision-models">
            {models
              .filter(m => m.kind === 'chat' && m.input_modalities.includes('image'))
              .map(m => (
                <option key={m.id} value={m.id} />
              ))}
          </datalist>
          <datalist id="embedding-models">
            {models
              .filter(m => m.kind === 'embedding')
              .map(m => (
                <option key={m.id} value={m.id}>
                  {m.input_modalities.includes('image') ? 'Multimodale · testo e immagini' : 'Testo'}
                </option>
              ))}
          </datalist>
        </fieldset>
      </form>
      </>
      )}

      {activeTab === 'tools' && (
      <section className="panel setup-card">
        <div className="setup-heading">
          <div>
            <span className="eyebrow">{tr('02 / STRUMENTI E SKILL', '02 / TOOLS & SKILLS')}</span>
            <h2>{tr('MCP, Script Python, Skill e Decision Model.', 'MCP, Python Scripts, Skills & Decision Models.')}</h2>
            <p>
              {tr(
                'Configura qui i server MCP (HTTP o locale stdio), gli script Python custom, la libreria Skill SKILL.md e i Decision Model Jev/Laya usati dai nodi del Flowgraph.',
                'Configure MCP servers (HTTP or local stdio), custom Python tools, SKILL.md library, and Jev/Laya decision models used by Flowgraph nodes.',
              )}
            </p>
          </div>
        </div>
        <div className="setup-integrations-grid">
          <div className="setup-subpanel">
            <h3>Server MCP (HTTP &amp; stdio)</h3>
            <MCPConnections
              value={mcpSelection}
              onChange={(key, val) => setMcpSelection(prev => ({ ...prev, [key]: val }))}
              disabled={disabled}
              allowLocalExecution={allowLocalExecution}
            />
          </div>
          <div className="setup-subpanel">
            <PythonToolsPanel disabled={disabled} allowLocalExecution={allowLocalExecution} />
          </div>
          <div className="setup-subpanel">
            <SkillsPanel disabled={disabled} />
          </div>
          <div className="setup-subpanel">
            <div className="setup-subpanel-header">
              <h3>Decision Model (Jev / Laya)</h3>
              <div className="integration-actions">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={disabled}
                  onClick={() => action('Aggiorna connessioni', loadDecisionConnections)}
                >
                  <RefreshCw size={14} />
                  Aggiorna
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={disabled}
                  onClick={() => setDecisionFormOpen(!decisionFormOpen)}
                >
                  <Plus size={14} />
                  Nuova connessione
                </button>
              </div>
            </div>
            {decisionConnections.length === 0 ? (
              <p className="muted-text" style={{ padding: '12px 0' }}>
                Nessuna connessione Jev o Laya configurata.
              </p>
            ) : (
              <div className="decision-connections-list">
                {decisionConnections.map(conn => (
                  <div className="decision-connection-item" key={conn.id}>
                    <div>
                      <strong>{conn.name}</strong>
                      <small>
                        {conn.provider.toUpperCase()}
                        {conn.url ? ` · ${conn.url}` : ''}
                      </small>
                    </div>
                    {confirmDeleteDecisionId === conn.id ? (
                      <div className="integration-actions">
                        <button
                          type="button"
                          className="studio-remove"
                          disabled={disabled}
                          onClick={() => deleteDecisionConnection(conn)}
                        >
                          <Trash2 size={14} />
                          Conferma
                        </button>
                        <button
                          type="button"
                          className="text-button"
                          disabled={disabled}
                          onClick={() => setConfirmDeleteDecisionId(null)}
                        >
                          Annulla
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="studio-remove"
                        aria-label={`Elimina connessione ${conn.name}`}
                        disabled={disabled}
                        onClick={() => setConfirmDeleteDecisionId(conn.id)}
                      >
                        <Trash2 size={14} />
                        Elimina
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
            {decisionFormOpen && (
              <div className="mcp-connection-form" style={{ marginTop: '12px' }}>
                <label>
                  Provider
                  <select
                    aria-label="Provider decision model"
                    disabled={disabled}
                    value={decisionProvider}
                    onChange={e => setDecisionProvider(e.target.value as 'jev' | 'laya')}
                  >
                    <option value="jev">Jev · TypeSafe System One</option>
                    <option value="laya">Laya · server locale</option>
                  </select>
                </label>
                <label>
                  Nome connessione
                  <input
                    aria-label="Nome connessione decision model"
                    disabled={disabled}
                    value={decisionName}
                    placeholder={decisionProvider === 'jev' ? 'Jev produzione' : 'Laya locale'}
                    onChange={e => setDecisionName(e.target.value)}
                  />
                </label>
                <label>
                  Endpoint /v1/systemone
                  <input
                    aria-label="Endpoint decision model impostazioni"
                    disabled={disabled}
                    value={decisionUrl}
                    placeholder={
                      decisionProvider === 'jev'
                        ? 'https://api.typesafe.ai/v1/systemone'
                        : 'http://127.0.0.1:8001/v1/systemone'
                    }
                    onChange={e => setDecisionUrl(e.target.value)}
                  />
                </label>
                <label>
                  Chiave API
                  <input
                    aria-label="Chiave API decision model impostazioni"
                    type="password"
                    autoComplete="new-password"
                    disabled={disabled}
                    value={decisionToken}
                    onChange={e => setDecisionToken(e.target.value)}
                  />
                </label>
                <div className="integration-actions">
                  <button
                    type="button"
                    className="primary-button"
                    disabled={disabled}
                    onClick={createDecisionConnection}
                  >
                    <Plus size={14} />
                    Salva connessione
                  </button>
                  <button
                    type="button"
                    className="text-button"
                    disabled={disabled}
                    onClick={() => setDecisionFormOpen(false)}
                  >
                    Chiudi
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </section>
      )}

      {activeTab === 'account' && (
      <>
      <section className="panel setup-card">
        <div className="setup-heading">
          <div>
            <span className="eyebrow">{tr('01 / ACCOUNT PERSONALE', '01 / PERSONAL ACCOUNT')}</span>
            <h2>{tr('Profilo e sessione.', 'Profile & session.')}</h2>
            <p>
              {user
                ? tr(
                    `Accesso attivo come ${user.username}. Dati, cronologia e chiavi restano isolati per account.`,
                    `Signed in as ${user.username}. Data, history, and keys remain isolated per account.`,
                  )
                : tr('Avvia con raglab serve per abilitare gli account personali.', 'Run with raglab serve to enable personal accounts.')}
            </p>
          </div>
          {account && (
            <button
              type="button"
              className="secondary-button"
              disabled={disabled}
              onClick={onLogout}
            >
              <LogOut size={14} />
              {tr('Esci', 'Sign out')}
            </button>
          )}
        </div>
      </section>

      <section className="panel setup-card">
        <div className="setup-heading">
          <div>
            <span className="eyebrow">{tr('02 / FUNZIONALITÀ SPERIMENTALI', '02 / EXPERIMENTAL FEATURES')}</span>
            <h2>{tr('Consulente di progetto.', 'Project Advisor.')}</h2>
            <p>
              {tr(
                'Lo sviluppo del Consulente multi-agente è temporaneamente in pausa. Puoi riattivarlo nella barra laterale quando vuoi consultare gli esperti teorici.',
                'Multi-agent Advisor development is currently paused. Toggle it on to show it in the left sidebar.',
              )}
            </p>
          </div>
          <span className="tag purple">{tr('Beta / In pausa', 'Beta / Paused')}</span>
        </div>
        <label className="setup-check beta-toggle-row">
          <input
            type="checkbox"
            role="switch"
            aria-label="Abilita Consulente (Beta / In pausa)"
            checked={advisorBetaEnabled}
            onChange={e => onToggleAdvisorBeta(e.target.checked)}
          />
          <span>
            <Bot size={15} style={{ verticalAlign: 'text-bottom', marginRight: '6px' }} />
            {tr('Mostra ', 'Show ')}<strong>{tr('Consulente (Beta / In pausa)', 'Advisor (Beta / Paused)')}</strong>{tr(' nella barra laterale', ' in sidebar')}
          </span>
        </label>
      </section>
      </>
      )}
    </div>
  );
}
