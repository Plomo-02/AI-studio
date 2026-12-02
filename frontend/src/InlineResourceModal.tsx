import { useEffect, useState, type FormEvent } from 'react';
import { BookOpen, Code2, LoaderCircle, Plug, Save, X } from 'lucide-react';
import { api } from './api';
import { formatStdioArgs, parseEnvJson, parseStdioArgs } from './toolHelpers';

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
name: mia-skill
description: Descrivi quando l'agente deve usare questa skill.
---

# Istruzioni

1. Specifica i passi operativi per l'agente.
`;

export function InlineResourceModal({ kind, onClose, onCreated }: InlineResourceModalProps) {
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
                env: parseEnvJson(mcpEnvText),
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
      setError(err instanceof Error ? err.message : 'Salvataggio risorsa non riuscito');
    } finally {
      setBusy(false);
    }
  }

  const title =
    activeKind === 'skill'
      ? 'Nuova Skill (SKILL.md)'
      : activeKind === 'python'
        ? 'Nuovo script Python custom'
        : activeKind === 'endpoint'
          ? 'Nuovo endpoint HTTP POST'
          : 'Nuova connessione MCP';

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
            aria-label="Chiudi finestra creazione risorsa"
            disabled={busy}
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </header>

        {(kind === 'python' || kind === 'endpoint') && (
          <div className="inline-resource-tabs" role="tablist" aria-label="Tipo strumento">
            <button
              type="button"
              role="tab"
              aria-selected={toolTab === 'python'}
              className={toolTab === 'python' ? 'active' : ''}
              onClick={() => switchToolTab('python')}
            >
              Script Python (-I)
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
          <div className="inline-resource-tabs" role="tablist" aria-label="Modalità creazione skill">
            <button
              type="button"
              role="tab"
              aria-selected={!skillImportMode}
              className={!skillImportMode ? 'active' : ''}
              onClick={() => setSkillImportMode(false)}
            >
              Compila campi
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={skillImportMode}
              className={skillImportMode ? 'active' : ''}
              onClick={() => setSkillImportMode(true)}
            >
              Importa SKILL.md
            </button>
          </div>
        )}

        <form className="inline-resource-form" onSubmit={submit}>
          {activeKind === 'skill' && skillImportMode ? (
            <label>
              Contenuto SKILL.md
              <textarea
                aria-label="Contenuto SKILL.md"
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
                Nome skill
                <input
                  aria-label="Nome nuova skill"
                  placeholder="rag-citations"
                  pattern="^[a-zA-Z0-9][a-zA-Z0-9._\-]{0,79}$"
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <label>
                Descrizione breve (usata nell’indice on-demand)
                <input
                  aria-label="Descrizione nuova skill"
                  placeholder="Quando attivare questa skill..."
                  required
                  disabled={busy}
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                />
              </label>
              <label>
                Istruzioni operative (Markdown)
                <textarea
                  aria-label="Istruzioni nuova skill"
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
                Nome funzione strumento
                <input
                  aria-label="Nome nuovo script Python"
                  placeholder="calcola_sconto"
                  pattern="^[a-zA-Z][a-zA-Z0-9_]*$"
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <label>
                Descrizione per l’agente
                <input
                  aria-label="Descrizione nuovo script Python"
                  placeholder="Descrivi parametri e scopo dello script."
                  required
                  disabled={busy}
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                />
              </label>
              <label>
                Codice Python (`def run(args: dict, context: dict):`)
                <textarea
                  aria-label="Codice nuovo script Python"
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
                Schema parametri (JSON Schema Draft 2020-12)
                <textarea
                  aria-label="Schema parametri nuovo script Python"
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
                    aria-label="Timeout script Python"
                    min={1}
                    max={30}
                    disabled={busy}
                    value={timeoutSeconds}
                    onChange={e => setTimeoutSeconds(Number(e.target.value))}
                  />
                </label>
                <label>
                  Max output (byte)
                  <input
                    type="number"
                    aria-label="Limite byte output script Python"
                    min={1024}
                    max={262144}
                    disabled={busy}
                    value={maxOutputBytes}
                    onChange={e => setMaxOutputBytes(Number(e.target.value))}
                  />
                </label>
              </div>
              <small>
                Eseguito in sottoprocesso isolato (`python -I`); richiede `RAG_ALLOW_LOCAL_EXECUTION=1`.
              </small>
            </>
          ) : activeKind === 'endpoint' ? (
            <>
              <label>
                Nome strumento HTTP
                <input
                  aria-label="Nome nuovo endpoint HTTP"
                  placeholder="somma_remota"
                  pattern="^[a-zA-Z][a-zA-Z0-9_]*$"
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <label>
                Descrizione per l’agente
                <input
                  aria-label="Descrizione nuovo endpoint HTTP"
                  placeholder="Cosa fa questo endpoint POST JSON."
                  required
                  disabled={busy}
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                />
              </label>
              <label>
                URL Endpoint POST
                <input
                  aria-label="URL nuovo endpoint HTTP"
                  placeholder="http://127.0.0.1:8766/somma"
                  required
                  disabled={busy}
                  value={endpointUrl}
                  onChange={e => setEndpointUrl(e.target.value)}
                />
              </label>
              <label>
                Token Bearer facoltativo
                <input
                  type="password"
                  aria-label="Token endpoint HTTP"
                  autoComplete="new-password"
                  placeholder="Facoltativo"
                  disabled={busy}
                  value={endpointToken}
                  onChange={e => setEndpointToken(e.target.value)}
                />
              </label>
              <label>
                Schema parametri (JSON Schema)
                <textarea
                  aria-label="Schema parametri endpoint HTTP"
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
                Nome connessione MCP
                <input
                  aria-label="Nome nuova connessione MCP"
                  placeholder="Filesystem locale o Docs MCP"
                  required
                  disabled={busy}
                  value={name}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <div className="inline-resource-row">
                <label>
                  Trasporto
                  <select
                    aria-label="Trasporto nuova connessione MCP"
                    disabled={busy}
                    value={mcpTransport}
                    onChange={e => setMcpTransport(e.target.value === 'stdio' ? 'stdio' : 'http')}
                  >
                    <option value="http">HTTP / SSE remoto</option>
                    <option value="stdio">stdio locale (subprocess)</option>
                  </select>
                </label>
                <label>
                  Protocollo
                  <select
                    aria-label="Protocollo nuova connessione MCP"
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
                    URL server MCP
                    <input
                      aria-label="URL nuovo server MCP"
                      placeholder="https://example.com/mcp"
                      required
                      disabled={busy}
                      value={mcpUrl}
                      onChange={e => setMcpUrl(e.target.value)}
                    />
                  </label>
                  <label>
                    Token Bearer facoltativo
                    <input
                      type="password"
                      aria-label="Token nuovo server MCP"
                      autoComplete="new-password"
                      placeholder="Facoltativo"
                      disabled={busy}
                      value={mcpToken}
                      onChange={e => setMcpToken(e.target.value)}
                    />
                  </label>
                </>
              ) : (
                <>
                  <label>
                    Comando stdio
                    <input
                      aria-label="Comando stdio MCP"
                      placeholder="npx o python3"
                      required
                      disabled={busy}
                      value={mcpCommand}
                      onChange={e => setMcpCommand(e.target.value)}
                    />
                  </label>
                  <label>
                    Argomenti CLI
                    <input
                      aria-label="Argomenti stdio MCP"
                      placeholder="-y @modelcontextprotocol/server-filesystem /path"
                      disabled={busy}
                      value={mcpArgsText}
                      onChange={e => setMcpArgsText(e.target.value)}
                    />
                  </label>
                  <label>
                    Directory di lavoro (facoltativa)
                    <input
                      aria-label="Directory di lavoro stdio MCP"
                      placeholder="/percorso/workspace"
                      disabled={busy}
                      value={mcpCwd}
                      onChange={e => setMcpCwd(e.target.value)}
                    />
                  </label>
                  <label>
                    Variabili ambiente (JSON chiave → stringa)
                    <textarea
                      aria-label="Variabili ambiente stdio MCP"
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
              Annulla
            </button>
            <button type="submit" className="primary-button" disabled={busy}>
              {busy ? <LoaderCircle size={14} className="spin" /> : <Save size={14} />}
              Crea e collega
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
