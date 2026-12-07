import { useEffect, useState } from 'react';
import { Bot, Check, Cpu, Plus, RefreshCw, Sparkles, Trash2, Wrench } from 'lucide-react';
import { api } from './api';
import { MCPConnections } from './MCPConnections';
import { invalidateProviderCache } from './ProviderOverrideField';
import { ProviderProfilesPanel } from './ProviderProfilesPanel';
import { PythonToolsPanel } from './PythonToolsPanel';
import { SkillsPanel } from './SkillsPanel';
import { useUIPreferences } from './uiPreferences';

type DecisionConnection = { id: string; name: string; provider: string; url?: string };

export function SetupPanel({
  onChanged,
  locked,
  onBusy,
  advisorBetaEnabled,
  onToggleAdvisorBeta,
  allowLocalExecution,
}: {
  onChanged: () => Promise<void>;
  locked: boolean;
  onBusy: (v: boolean) => void;
  advisorBetaEnabled: boolean;
  onToggleAdvisorBeta: (enabled: boolean) => void;
  allowLocalExecution?: boolean;
}) {
  const { tr } = useUIPreferences();
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState('');
  const [activeTab, setActiveTab] = useState<'providers' | 'tools' | 'beta'>('providers');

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

  async function loadDecisionConnections() {
    const rows = await api<DecisionConnection[]>('/api/decisions/connections');
    setDecisionConnections(rows);
  }

  useEffect(() => {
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
          aria-selected={activeTab === 'beta'}
          className={`setup-tab ${activeTab === 'beta' ? 'active' : ''}`}
          onClick={() => setActiveTab('beta')}
        >
          <Sparkles size={14} />
          {tr('Sperimentali & Beta', 'Experimental & Beta')}
        </button>
      </div>

      {activeTab === 'providers' && (
      <ProviderProfilesPanel
        disabled={disabled}
        onChanged={async () => {
          invalidateProviderCache();
          await onChanged();
        }}
      />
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

      {activeTab === 'beta' && (
      <section className="panel setup-card">
        <div className="setup-heading">
          <div>
            <span className="eyebrow">{tr('01 / FUNZIONALITÀ SPERIMENTALI', '01 / EXPERIMENTAL FEATURES')}</span>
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
      )}
    </div>
  );
}
