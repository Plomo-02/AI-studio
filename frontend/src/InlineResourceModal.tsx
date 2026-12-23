import { useEffect, useState, type FormEvent } from 'react';
import { BookOpen, Code2, LoaderCircle, Plug, Save, X } from 'lucide-react';
import { api } from './api';
import { formatStdioArgs, parseEnvJson, parseStdioArgs } from './toolHelpers';
import { useUIPreferences } from './uiPreferences';

export type InlineResourceKind = 'skill' | 'python' | 'endpoint' | 'mcp';

export interface InlineResourceModalProps {
  kind: InlineResourceKind | null;
  onClose: () => void;
  onCreated: (kind: InlineResourceKind, created: Record<string, unknown>) => void;
}

const DEFAULT_PYTHON_SCHEMA = JSON.stringify(
  {
    type: 'object',
    properties: {
      query: { type: 'string' },
    },
    additionalProperties: false,
  },
  null,
  2,
);

const DEFAULT_PYTHON_CODE = `def run(args: dict, context: dict):
    return {"result": args}
`;

const DEFAULT_ENDPOINT_SCHEMA = JSON.stringify(
  {
    type: 'object',
    properties: {
      a: { type: 'number' },
      b: { type: 'number' },
    },
    required: ['a', 'b'],
    additionalProperties: false,
  },
  null,
  2,
);

const SAMPLE_SKILL_MD = `---
name: my-skill
description: Describe when the agent should load this skill.
---

# Instructions

1. Specify operational steps for the agent.
`;

export function InlineResourceModal({ kind, onClose, onCreated }: InlineResourceModalProps) {
  const { locale, tr } = useUIPreferences();
  const [toolTab, setToolTab] = useState<'python' | 'endpoint'>('python');
  const [skillImportMode, setSkillImportMode] = useState(false);

  // Shared fields
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');

  // Skill fields
  const [instructions, setInstructions] = useState('');
  const [skillMarkdown, setSkillMarkdown] = useState(SAMPLE_SKILL_MD);

  // Python & Endpoint fields
  const [schemaText, setSchemaText] = useState(DEFAULT_PYTHON_SCHEMA);
  const [code, setCode] = useState(DEFAULT_PYTHON_CODE);
  const [timeoutSeconds, setTimeoutSeconds] = useState(10);
  const [maxOutputBytes, setMaxOutputBytes] = useState(65536);
  const [endpointUrl, setEndpointUrl] = useState('');
  const [endpointToken, setEndpointToken] = useState('');

  // MCP fields
  const [mcpTransport, setMcpTransport] = useState<'http' | 'stdio'>('http');
  const [mcpUrl, setMcpUrl] = useState('');
  const [mcpToken, setMcpToken] = useState('');
  const [mcpCommand, setMcpCommand] = useState('');
  const [mcpArgsText, setMcpArgsText] = useState(formatStdioArgs([]));
  const [mcpCwd, setMcpCwd] = useState('');
  const [mcpEnvText, setMcpEnvText] = useState('{}');
  const [mcpProtocol, setMcpProtocol] = useState('2025-11-25');

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!kind) return;
    setError('');
    setBusy(false);
    setName('');
    setDescription('');
    setInstructions('');
    setSkillImportMode(false);
    setSkillMarkdown(SAMPLE_SKILL_MD);
    setToolTab(kind === 'endpoint' ? 'endpoint' : 'python');
    setSchemaText(kind === 'endpoint' ? DEFAULT_ENDPOINT_SCHEMA : DEFAULT_PYTHON_SCHEMA);
    setCode(DEFAULT_PYTHON_CODE);
    setTimeoutSeconds(kind === 'endpoint' ? 15 : 10);
    setMaxOutputBytes(65536);
    setEndpointUrl('');
    setEndpointToken('');
    setMcpTransport('http');
    setMcpUrl('');
    setMcpToken('');
    setMcpCommand('');
    setMcpArgsText('');
    setMcpCwd('');
    setMcpEnvText('{}');
    setMcpProtocol('2025-11-25');
  }, [kind]);

  useEffect(() => {
    if (!kind) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [kind, busy, onClose]);

  if (!kind) return null;

  const activeKind: InlineResourceKind =
    kind === 'python' || kind === 'endpoint' ? toolTab : kind;

  function switchToolTab(nextTab: 'python' | 'endpoint') {
    setToolTab(nextTab);
    setError('');
    setSchemaText(nextTab === 'endpoint' ? DEFAULT_ENDPOINT_SCHEMA : DEFAULT_PYTHON_SCHEMA);
    setTimeoutSeconds(nextTab === 'endpoint' ? 15 : 10);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      let created: Record<string, unknown>;
      if (activeKind === 'skill') {
        if (skillImportMode) {
          created = await api<Record<string, unknown>>('/api/skills/import', {
            content: skillMarkdown,
            filename: 'SKILL.md',
          });
        } else {
          created = await api<Record<string, unknown>>('/api/skills', {
            name: name.trim(),
            description: description.trim(),
            instructions: instructions.trim(),
            filename: `${name.trim() || 'skill'}.SKILL.md`,
          });
        }
      } else if (activeKind === 'python') {
        const input_schema = JSON.parse(schemaText) as Record<string, unknown>;
        created = await api<Record<string, unknown>>('/api/tools/python', {
          name: name.trim(),
          description: description.trim(),
          input_schema,
          code,
          timeout_seconds: timeoutSeconds,
          max_output_bytes: maxOutputBytes,
        });
      } else if (activeKind === 'endpoint') {
        const input_schema = JSON.parse(schemaText) as Record<string, unknown>;
        created = await api<Record<string, unknown>>('/api/tools/endpoints', {
          name: name.trim(),
          description: description.trim(),
          url: endpointUrl.trim(),
          input_schema,
          timeout_seconds: timeoutSeconds,
          ...(endpointToken ? { token: endpointToken } : {}),
        });
      } else {
        const payload =
          mcpTransport === 'stdio'
            ? {
                name: name.trim(),
                transport: 'stdio',
                command: mcpCommand.trim(),
                args: parseStdioArgs(mcpArgsText),
                cwd: mcpCwd.trim(),
                env: parseEnvJson(mcpEnvText, locale),
                protocol: mcpProtocol,
              }
            : {
                name: name.trim(),
                transport: 'http',
                url: mcpUrl.trim(),
                protocol: mcpProtocol,
                auth: 'bearer',
                ...(mcpToken ? { token: mcpToken } : {}),
              };
        created = await api<Record<string, unknown>>('/api/mcp/connections', payload);
      }
      onCreated(activeKind, created);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : tr('Salvataggio risorsa non riuscito', 'Failed to save resource'));
    } finally {
      setBusy(false);
    }
  }

  const title =
    activeKind === 'skill'
      ? tr('Nuova Skill (SKILL.md)', 'New Skill (SKILL.md)')
      : activeKind === 'python'
        ? tr('Nuovo script Python custom', 'New custom Python script')
        : activeKind === 'endpoint'
          ? tr('Nuovo endpoint HTTP POST', 'New HTTP POST endpoint')
          : tr('Nuova connessione MCP', 'New MCP connection');

  const Icon = activeKind === 'skill' ? BookOpen : activeKind === 'mcp' ? Plug : Code2;

  return (
    <div
      className="inline-resource-backdrop"
      role="presentation"
      onClick={event => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
    >
      <div
        className="inline-resource-modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <header className="inline-resource-header">
          <div className="inline-resource-title">
            <Icon size={16} />
            <h3>{title}</h3>
          </div>
          <button
            type="button"
            className="inline-resource-close"
            aria-label={tr('Chiudi finestra creazione risorsa', 'Close resource modal')}
            disabled={busy}
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </header>

        {(kind === 'python' || kind === 'endpoint') && (
          <div className="inline-resource-tabs" role="tablist" aria-label={tr('Tipo strumento', 'Tool type')}>
            <button
              type="button"
              role="tab"
              aria-selected={toolTab === 'python'}
              className={toolTab === 'python' ? 'active' : ''}
              onClick={() => switchToolTab('python')}
            >
              {tr('Script Python (-I)', 'Python Script (-I)')}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={toolTab === 'endpoint'}
              className={toolTab === 'endpoint' ? 'active' : ''}
              onClick={() => switchToolTab('endpoint')}
            >
              Endpoint HTTP POST
            </button>
          </div>
        )}

        {activeKind === 'skill' && (
          <div className="inline-resource-tabs" role="tablist" aria-label={tr('Modalità creazione skill', 'Skill creation mode')}>
            <button
              type="button"
              role="tab"
              aria-selected={!skillImportMode}
              className={!skillImportMode ? 'active' : ''}
              onClick={() => setSkillImportMode(false)}
            >
              {tr('Compila campi', 'Fill fields')}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={skillImportMode}
              className={skillImportMode ? 'active' : ''}
              onClick={() => setSkillImportMode(true)}
            >
              {tr('Importa SKILL.md', 'Import SKILL.md')}
            </button>
          </div>
        )}

        <form className="inline-resource-form" onSubmit={submit}>
          {activeKind === 'skill' && skillImportMode ? (
            <label>
              {tr('Contenuto SKILL.md', 'SKILL.md content')}
              <textarea
                aria-label={tr('Contenuto SKILL.md', 'SKILL.md content')}
                rows={10}
                spellCheck={false}
                disabled={busy}
                value={skillMarkdown}
                onChange={e => setSkillMarkdown(e.target.value)}
              />
            </label>
          ) : activeKind === 'skill' ? (
            <>
              <label>
                {tr('Nome skill', 'Skill name')}
                <input
                  aria-label={tr('Nome nuova skill', 'New skill name')}
                  placeholder="rag-citations"
                  pattern="^[a-zA-Z0-9][a-zA-Z0-9._\-]{0,79}$"
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <label>
                {tr('Descrizione breve (usata nell’indice on-demand)', 'Short description (used in on-demand index)')}
                <input
                  aria-label={tr('Descrizione nuova skill', 'New skill description')}
                  placeholder={tr('Quando attivare questa skill...', 'When to activate this skill...')}
                  required
                  disabled={busy}
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                />
              </label>
              <label>
                {tr('Istruzioni operative (Markdown)', 'Instructions (Markdown)')}
                <textarea
                  aria-label={tr('Istruzioni nuova skill', 'New skill instructions')}
                  rows={7}
                  required
                  disabled={busy}
                  value={instructions}
                  onChange={e => setInstructions(e.target.value)}
                />
              </label>
            </>
          ) : activeKind === 'python' ? (
            <>
              <label>
                {tr('Nome funzione strumento', 'Tool function name')}
                <input
                  aria-label={tr('Nome nuovo script Python', 'New Python script name')}
                  placeholder="compute_discount"
                  pattern="^[a-zA-Z][a-zA-Z0-9_]*$"
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <label>
                {tr('Descrizione per l’agente', 'Description for agent')}
                <input
                  aria-label={tr('Descrizione nuovo script Python', 'New Python script description')}
                  placeholder={tr('Descrivi parametri e scopo dello script.', 'Describe script parameters and purpose.')}
                  required
                  disabled={busy}
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                />
              </label>
              <label>
                {tr('Codice Python', 'Python code')} (`def run(args: dict, context: dict):`)
                <textarea
                  aria-label={tr('Codice nuovo script Python', 'New Python script code')}
                  className="inline-resource-code"
                  rows={6}
                  spellCheck={false}
                  required
                  disabled={busy}
                  value={code}
                  onChange={e => setCode(e.target.value)}
                />
              </label>
              <label>
                {tr('Schema parametri (JSON Schema Draft 2020-12)', 'Parameter schema (JSON Schema Draft 2020-12)')}
                <textarea
                  aria-label={tr('Schema parametri nuovo script Python', 'New Python script parameter schema')}
                  className="inline-resource-code"
                  rows={5}
                  spellCheck={false}
                  disabled={busy}
                  value={schemaText}
                  onChange={e => setSchemaText(e.target.value)}
                />
              </label>
              <div className="inline-resource-row">
                <label>
                  Timeout (s)
                  <input
                    type="number"
                    aria-label={tr('Timeout script Python', 'Python script timeout')}
                    min={1}
                    max={30}
                    disabled={busy}
                    value={timeoutSeconds}
                    onChange={e => setTimeoutSeconds(Number(e.target.value))}
                  />
                </label>
                <label>
                  Max output (bytes)
                  <input
                    type="number"
                    aria-label={tr('Limite byte output script Python', 'Python script max output bytes')}
                    min={1024}
                    max={262144}
                    disabled={busy}
                    value={maxOutputBytes}
                    onChange={e => setMaxOutputBytes(Number(e.target.value))}
                  />
                </label>
              </div>
              <small>
                {tr(
                  'Eseguito in sottoprocesso isolato (`python -I`); richiede `RAG_ALLOW_LOCAL_EXECUTION=1`.',
                  'Executed in an isolated subprocess (`python -I`); requires `RAG_ALLOW_LOCAL_EXECUTION=1`.',
                )}
              </small>
            </>
          ) : activeKind === 'endpoint' ? (
            <>
              <label>
                {tr('Nome strumento HTTP', 'HTTP tool name')}
                <input
                  aria-label={tr('Nome nuovo endpoint HTTP', 'New HTTP endpoint name')}
                  placeholder="remote_sum"
                  pattern="^[a-zA-Z][a-zA-Z0-9_]*$"
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <label>
                {tr('Descrizione per l’agente', 'Description for agent')}
                <input
                  aria-label={tr('Descrizione nuovo endpoint HTTP', 'New HTTP endpoint description')}
                  placeholder={tr('Cosa fa questo endpoint POST JSON.', 'What this JSON POST endpoint does.')}
                  required
                  disabled={busy}
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                />
              </label>
              <label>
                URL Endpoint POST
                <input
                  aria-label={tr('URL nuovo endpoint HTTP', 'New HTTP endpoint URL')}
                  placeholder="http://127.0.0.1:8766/sum"
                  required
                  disabled={busy}
                  value={endpointUrl}
                  onChange={e => setEndpointUrl(e.target.value)}
                />
              </label>
              <label>
                {tr('Token Bearer facoltativo', 'Optional Bearer token')}
                <input
                  type="password"
                  aria-label={tr('Token endpoint HTTP', 'HTTP endpoint token')}
                  autoComplete="new-password"
                  placeholder={tr('Facoltativo', 'Optional')}
                  disabled={busy}
                  value={endpointToken}
                  onChange={e => setEndpointToken(e.target.value)}
                />
              </label>
              <label>
                {tr('Schema parametri (JSON Schema)', 'Parameter schema (JSON Schema)')}
                <textarea
                  aria-label={tr('Schema parametri endpoint HTTP', 'HTTP endpoint parameter schema')}
                  className="inline-resource-code"
                  rows={5}
                  spellCheck={false}
                  disabled={busy}
                  value={schemaText}
                  onChange={e => setSchemaText(e.target.value)}
                />
              </label>
            </>
          ) : (
            <>
              <label>
                {tr('Nome connessione MCP', 'MCP connection name')}
                <input
                  aria-label={tr('Nome nuova connessione MCP', 'New MCP connection name')}
                  placeholder={tr('Filesystem locale o Docs MCP', 'Local filesystem or Docs MCP')}
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <div className="inline-resource-row">
                <label>
                  {tr('Trasporto', 'Transport')}
                  <select
                    aria-label={tr('Trasporto nuova connessione MCP', 'New MCP transport')}
                    disabled={busy}
                    value={mcpTransport}
                    onChange={e => setMcpTransport(e.target.value === 'stdio' ? 'stdio' : 'http')}
                  >
                    <option value="http">{tr('HTTP / SSE remoto', 'Remote HTTP / SSE')}</option>
                    <option value="stdio">{tr('stdio locale (subprocess)', 'Local stdio (subprocess)')}</option>
                  </select>
                </label>
                <label>
                  {tr('Protocollo', 'Protocol')}
                  <select
                    aria-label={tr('Protocollo nuova connessione MCP', 'New MCP protocol')}
                    disabled={busy}
                    value={mcpProtocol}
                    onChange={e => setMcpProtocol(e.target.value)}
                  >
                    <option value="2025-11-25">2025-11-25</option>
                    <option value="2025-06-18">2025-06-18</option>
                    <option value="2025-03-26">2025-03-26</option>
                    {mcpTransport === 'http' && <option value="2026-07-28">2026-07-28</option>}
                  </select>
                </label>
              </div>
              {mcpTransport === 'http' ? (
                <>
                  <label>
                    {tr('URL server MCP', 'MCP server URL')}
                    <input
                      aria-label={tr('URL nuovo server MCP', 'New MCP server URL')}
                      placeholder="https://example.com/mcp"
                      required
                      disabled={busy}
                      value={mcpUrl}
                      onChange={e => setMcpUrl(e.target.value)}
                    />
                  </label>
                  <label>
                    {tr('Token Bearer facoltativo', 'Optional Bearer token')}
                    <input
                      type="password"
                      aria-label={tr('Token nuovo server MCP', 'New MCP server token')}
                      autoComplete="new-password"
                      placeholder={tr('Facoltativo', 'Optional')}
                      disabled={busy}
                      value={mcpToken}
                      onChange={e => setMcpToken(e.target.value)}
                    />
                  </label>
                </>
              ) : (
                <>
                  <label>
                    {tr('Comando stdio', 'stdio command')}
                    <input
                      aria-label={tr('Comando stdio MCP', 'MCP stdio command')}
                      placeholder={tr('npx o python3', 'npx or python3')}
                      required
                      disabled={busy}
                      value={mcpCommand}
                      onChange={e => setMcpCommand(e.target.value)}
                    />
                  </label>
                  <label>
                    {tr('Argomenti CLI', 'CLI arguments')}
                    <input
                      aria-label={tr('Argomenti stdio MCP', 'MCP stdio args')}
                      placeholder="-y @modelcontextprotocol/server-filesystem /path"
                      disabled={busy}
                      value={mcpArgsText}
                      onChange={e => setMcpArgsText(e.target.value)}
                    />
                  </label>
                  <label>
                    {tr('Directory di lavoro (facoltativa)', 'Working directory (optional)')}
                    <input
                      aria-label={tr('Directory di lavoro stdio MCP', 'MCP stdio working directory')}
                      placeholder="/path/to/workspace"
                      disabled={busy}
                      value={mcpCwd}
                      onChange={e => setMcpCwd(e.target.value)}
                    />
                  </label>
                  <label>
                    {tr('Variabili ambiente (JSON chiave → stringa)', 'Environment variables (JSON key → string)')}
                    <textarea
                      aria-label={tr('Variabili ambiente stdio MCP', 'MCP stdio env variables')}
                      className="inline-resource-code"
                      rows={3}
                      spellCheck={false}
                      disabled={busy}
                      value={mcpEnvText}
                      onChange={e => setMcpEnvText(e.target.value)}
                    />
                  </label>
                </>
              )}
            </>
          )}

          {error && (
            <p className="inline-resource-error" role="alert">
              {error}
            </p>
          )}

          <div className="inline-resource-actions">
            <button type="button" className="secondary-button" disabled={busy} onClick={onClose}>
              {tr('Annulla', 'Cancel')}
            </button>
            <button type="submit" className="primary-button" disabled={busy}>
              {busy ? <LoaderCircle size={14} className="spin" /> : <Save size={14} />}
              {tr('Crea e collega', 'Create & link')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
