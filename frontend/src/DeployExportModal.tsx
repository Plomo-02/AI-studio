import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownToLine,
  Box,
  Check,
  Code2,
  Copy,
  LoaderCircle,
  ShieldCheck,
  Terminal,
  X,
} from 'lucide-react';
import { api } from './api';
import type { Graph } from './graphTypes';
import { useUIPreferences, type Locale } from './uiPreferences';

export type DeployProviderSummary = {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  is_local: boolean;
  needs_api_key_env: boolean;
  env_var: string | null;
  url_env_var: string | null;
};

export type DeployIndexSummary = {
  id: string;
  name: string;
  documents: number;
  chunks: number;
  has_vectors: boolean;
  vector_count: number;
  has_knowledge_graph: boolean;
};

export type DeployEnvVar = {
  name: string;
  description: string;
  required: boolean;
  default_value: string;
};

export type StandaloneFile = {
  path: string;
  language: string;
  content: string;
};

export type DeployPreviewResponse = {
  slug: string;
  summary: {
    name: string;
    slug: string;
    port: number;
    node_count: number;
    edge_count: number;
    node_types: string[];
    active_index_id: string | null;
    indexes: DeployIndexSummary[];
    total_documents: number;
    total_chunks: number;
    vector_index_count: number;
    knowledge_graph_count: number;
    requires_embeddings: boolean;
    uses_knowledge_graph: boolean;
    has_strategy_graph: boolean;
    needs_local_execution: boolean;
    has_local_provider: boolean;
    providers: DeployProviderSummary[];
    skills_count: number;
    python_tools_count: number;
    endpoint_tools_count: number;
    mcp_connections_count: number;
    decision_connections_count: number;
    tokenizer_bundled_available: boolean;
    include_corpus: boolean;
    enable_ingest: boolean;
  };
  env_vars: DeployEnvVar[];
  docker_files_list: string[];
  standalone_python: {
    slug: string;
    compatible: boolean;
    supported_nodes: string[];
    unsupported_nodes: string[];
    warnings: string[];
    files: StandaloneFile[];
  };
};

export function slugifyDeployName(raw: string): string {
  const cleaned = raw
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48)
    .replace(/-+$/g, '');
  if (!cleaned || !/^[a-z0-9]/.test(cleaned)) return 'ai-studio-agent';
  return cleaned;
}

export function buildDockerDeployPayload(params: {
  graph: Graph;
  indexId?: string | null;
  name: string;
  serviceName: string;
  port: number;
  includeCorpus: boolean;
  enableIngest: boolean;
  locale: Locale;
}) {
  return {
    graph: params.graph,
    index_id: params.indexId || null,
    name: params.name.trim() || 'ai-studio-agent',
    service_name: params.serviceName.trim() || slugifyDeployName(params.name),
    port: Math.min(65535, Math.max(1024, Math.round(params.port) || 8080)),
    include_corpus: params.includeCorpus,
    enable_ingest: params.enableIngest,
    include_tokenizer: true,
    locale: params.locale,
  };
}

export function buildPythonDeployPayload(params: {
  graph: Graph;
  indexId?: string | null;
  name: string;
  serviceName: string;
  port: number;
  enableIngest: boolean;
  locale: Locale;
}) {
  return {
    graph: params.graph,
    index_id: params.indexId || null,
    name: params.name.trim() || 'ai-studio-agent',
    service_name: params.serviceName.trim() || slugifyDeployName(params.name),
    port: Math.min(65535, Math.max(1024, Math.round(params.port) || 8080)),
    enable_ingest: params.enableIngest,
    locale: params.locale,
  };
}

function triggerBlobDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function extractFilename(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const match = disposition.match(/filename="?([^";]+)"?/i);
  return match?.[1] || fallback;
}

export function DeployExportModal({
  graph,
  indexId,
  hasIndex,
  name,
  onClose,
}: {
  graph: Graph;
  indexId?: string | null;
  hasIndex: boolean;
  name: string;
  onClose: () => void;
}) {
  const { locale, tr } = useUIPreferences();
  const [tab, setTab] = useState<'docker' | 'python'>('docker');
  const [serviceName, setServiceName] = useState(() => slugifyDeployName(name));
  const [port, setPort] = useState(8080);
  const [includeCorpus, setIncludeCorpus] = useState(hasIndex);
  const [enableIngest, setEnableIngest] = useState(true);
  const [preview, setPreview] = useState<DeployPreviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState('');
  const [activeFile, setActiveFile] = useState('pipeline.py');
  const [copiedKey, setCopiedKey] = useState('');
  const copyTimer = useRef<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose();
    }
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
      abortRef.current?.abort();
    };
  }, [onClose]);

  const loadPreview = useCallback(async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError('');
    try {
      const payload = buildDockerDeployPayload({
        graph,
        indexId,
        name,
        serviceName,
        port,
        includeCorpus,
        enableIngest,
        locale,
      });
      const data = await api<DeployPreviewResponse>('/api/graphs/deploy/preview', payload, {
        signal: controller.signal,
        fallbackMessage: tr(
          'Impossibile analizzare il Flowgraph per l’esportazione.',
          'Could not analyze the Flowgraph for export.',
        ),
      });
      if (!controller.signal.aborted) {
        setPreview(data);
        if (
          data.standalone_python.files.length > 0 &&
          !data.standalone_python.files.some(f => f.path === activeFile)
        ) {
          setActiveFile(data.standalone_python.files[0].path);
        }
      }
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(
          err instanceof Error
            ? err.message
            : tr('Errore durante la preparazione dell’anteprima.', 'Failed to prepare export preview.'),
        );
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [activeFile, enableIngest, graph, includeCorpus, indexId, locale, name, port, serviceName, tr]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadPreview();
    }, 180);
    return () => window.clearTimeout(timer);
  }, [loadPreview]);

  async function copyText(key: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
      copyTimer.current = window.setTimeout(() => setCopiedKey(''), 1800);
    } catch {
      setError(tr('Impossibile copiare negli appunti.', 'Could not copy to clipboard.'));
    }
  }

  async function downloadBundle(kind: 'docker' | 'python') {
    setDownloading(true);
    setError('');
    try {
      const slug = preview?.slug || slugifyDeployName(serviceName || name);
      const endpoint =
        kind === 'docker' ? '/api/graphs/deploy/docker-bundle' : '/api/graphs/deploy/python-bundle';
      const payload =
        kind === 'docker'
          ? buildDockerDeployPayload({
              graph,
              indexId,
              name,
              serviceName,
              port,
              includeCorpus,
              enableIngest,
              locale,
            })
          : buildPythonDeployPayload({
              graph,
              indexId,
              name,
              serviceName,
              port,
              enableIngest,
              locale,
            });
      const fallbackFilename =
        kind === 'docker' ? `${slug}-docker-snapshot.zip` : `${slug}-python-standalone.zip`;
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-UI-Locale': locale },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        let detail = tr('Esportazione non riuscita.', 'Export failed.');
        try {
          const errJson = (await response.json()) as { detail?: string };
          if (errJson.detail) detail = errJson.detail;
        } catch {
          /* ignore parse errors */
        }
        throw new Error(detail);
      }
      const blob = await response.blob();
      const filename = extractFilename(response.headers.get('Content-Disposition'), fallbackFilename);
      triggerBlobDownload(blob, filename);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : tr('Download non riuscito.', 'Download failed.'),
      );
    } finally {
      setDownloading(false);
    }
  }

  const slug = preview?.slug || slugifyDeployName(serviceName || name);
  const safePort = Math.min(65535, Math.max(1024, Math.round(port) || 8080));
  const launchSnippet = [
    `unzip ${slug}-docker-snapshot.zip -d ${slug}`,
    `cd ${slug}`,
    'cp .env.example .env  # add API keys if needed',
    'docker compose up -d --build',
  ].join('\n');
  const curlSnippet = [
    `curl -X POST http://localhost:${safePort}/invoke \\`,
    '  -H "Content-Type: application/json" \\',
    `  -d '{"question": "${locale === 'it' ? 'Quali sono i punti principali?' : 'What are the key points?'}"}'`,
  ].join('\n');
  const selectedFile =
    preview?.standalone_python.files.find(f => f.path === activeFile) ||
    preview?.standalone_python.files[0] ||
    null;

  return (
    <div
      className="deploy-modal-backdrop"
      role="presentation"
      onClick={event => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="deploy-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="deploy-modal-title"
      >
        <header className="deploy-modal-header">
          <div>
            <h2 id="deploy-modal-title">{tr('Esporta / Deploy', 'Export / Deploy')}</h2>
            <p className="deploy-modal-subtitle">
              {tr(
                'Confeziona il tuo Flowgraph come microservizio Docker pronto al lancio o come codice Python standalone.',
                'Package your Flowgraph as a ready-to-run Docker microservice or standalone Python code.',
              )}
            </p>
          </div>
          <button
            type="button"
            className="studio-icon-button"
            aria-label={tr('Chiudi modale esportazione', 'Close export modal')}
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </header>

        <div className="deploy-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'docker'}
            className={`deploy-tab ${tab === 'docker' ? 'active' : ''}`}
            onClick={() => setTab('docker')}
          >
            <Box size={15} />
            <span>{tr('Snapshot Docker Compose', 'Docker Compose Snapshot')}</span>
            <span className="deploy-badge-recommended">
              {tr('Consigliato · 100%', 'Recommended · 100%')}
            </span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'python'}
            className={`deploy-tab ${tab === 'python' ? 'active' : ''}`}
            onClick={() => setTab('python')}
          >
            <Code2 size={15} />
            <span>{tr('Codice Python Standalone', 'Standalone Python Code')}</span>
          </button>
        </div>

        <div className="deploy-modal-body">
          {error && (
            <div className="deploy-alert error" role="alert">
              <AlertTriangle size={15} />
              <span>{error}</span>
            </div>
          )}

          {tab === 'docker' && (
            <div className="deploy-section" role="tabpanel">
              <div className="deploy-form-grid">
                <label className="deploy-field">
                  <span>{tr('Nome servizio / container', 'Service / container name')}</span>
                  <input
                    type="text"
                    value={serviceName}
                    maxLength={48}
                    placeholder="ai-studio-agent"
                    onChange={e => setServiceName(e.target.value)}
                  />
                </label>
                <label className="deploy-field deploy-field-port">
                  <span>{tr('Porta locale', 'Host port')}</span>
                  <input
                    type="number"
                    min={1024}
                    max={65535}
                    value={port}
                    onChange={e => setPort(Number(e.target.value) || 8080)}
                  />
                </label>
              </div>

              <div className="deploy-toggles">
                <label className={`deploy-toggle ${!hasIndex ? 'is-disabled' : ''}`}>
                  <input
                    type="checkbox"
                    checked={includeCorpus && hasIndex}
                    disabled={!hasIndex}
                    onChange={e => setIncludeCorpus(e.target.checked)}
                  />
                  <span>
                    <strong>
                      {tr(
                        'Includi indici e vettori nello snapshot',
                        'Include indexes and vectors in snapshot',
                      )}
                    </strong>
                    <small>
                      {hasIndex
                        ? tr(
                            'Congela documenti, chunk, embedding e GraphRAG nello zip. Disattiva per esportare un’architettura vuota pronta a ricevere file via POST /ingest.',
                            'Freezes documents, chunks, embeddings, and GraphRAG inside the zip. Turn off to deploy an empty service ready for POST /ingest.',
                          )
                        : tr(
                            'Nessun indice attivo nel workspace: verrà esportata l’architettura pronta per POST /ingest.',
                            'No active index in workspace: exporting architecture ready for POST /ingest.',
                          )}
                    </small>
                  </span>
                </label>

                <label className="deploy-toggle">
                  <input
                    type="checkbox"
                    checked={enableIngest}
                    onChange={e => setEnableIngest(e.target.checked)}
                  />
                  <span>
                    <strong>
                      {tr(
                        'Abilita endpoint POST /ingest (aggiornamento documenti a caldo)',
                        'Enable POST /ingest endpoint (live document updates)',
                      )}
                    </strong>
                    <small>
                      {tr(
                        'Permette di caricare nuovi PDF/Markdown via API senza ricostruire il container.',
                        'Allows uploading new PDF/Markdown documents via API without rebuilding the container.',
                      )}
                    </small>
                  </span>
                </label>
              </div>

              <div className="deploy-security-note">
                <ShieldCheck size={16} />
                <span>
                  {tr(
                    'Sicurezza open-source: nessuna chiave API, token o master.key viene esportata nello zip. Troverai solo un file .env.example pulito.',
                    'Open-source safe: zero API keys, tokens, or master.key files are included in the zip. Only a clean .env.example template is exported.',
                  )}
                </span>
              </div>

              {loading && !preview ? (
                <div className="deploy-loading">
                  <LoaderCircle size={16} className="spin" />
                  <span>{tr('Analisi snapshot in corso…', 'Analyzing snapshot…')}</span>
                </div>
              ) : (
                preview && (
                  <>
                    <div className="deploy-summary-card">
                      <div className="deploy-pills">
                        <span className="deploy-pill">
                          {preview.summary.node_count} {tr('nodi', 'nodes')}
                        </span>
                        {preview.summary.include_corpus && preview.summary.total_documents > 0 ? (
                          <>
                            <span className="deploy-pill">
                              {preview.summary.total_documents} {tr('documenti', 'documents')}
                            </span>
                            <span className="deploy-pill">
                              {preview.summary.total_chunks} chunk
                            </span>
                            <span className="deploy-pill">
                              {preview.summary.vector_index_count} {tr('indici vettoriali', 'vector indexes')}
                            </span>
                            {preview.summary.knowledge_graph_count > 0 && (
                              <span className="deploy-pill">
                                {preview.summary.knowledge_graph_count} GraphRAG
                              </span>
                            )}
                          </>
                        ) : (
                          <span className="deploy-pill muted">
                            {tr('Architettura vuota (pronta per /ingest)', 'Empty corpus (ready for /ingest)')}
                          </span>
                        )}
                        {preview.summary.has_local_provider && (
                          <span className="deploy-pill accent">
                            {tr('Ollama/vLLM auto-bridge (host.docker.internal)', 'Ollama/vLLM auto-bridge')}
                          </span>
                        )}
                        {preview.summary.endpoint_tools_count +
                          preview.summary.python_tools_count +
                          preview.summary.mcp_connections_count +
                          preview.summary.skills_count >
                          0 && (
                          <span className="deploy-pill">
                            {preview.summary.endpoint_tools_count +
                              preview.summary.python_tools_count +
                              preview.summary.mcp_connections_count}{' '}
                            tool · {preview.summary.skills_count} skill
                          </span>
                        )}
                      </div>

                      {preview.env_vars.length > 0 && (
                        <div className="deploy-env-list">
                          <span className="deploy-mini-heading">
                            {tr('Variabili in .env.example', 'Variables in .env.example')}
                          </span>
                          <div className="deploy-env-grid">
                            {preview.env_vars.map(item => (
                              <div className="deploy-env-row" key={item.name}>
                                <code>{item.name}</code>
                                <small>{item.description}</small>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="deploy-quickstart">
                      <div className="deploy-quickstart-head">
                        <span>
                          <Terminal size={13} />
                          {tr('Avvio in 3 passaggi', 'Launch in 3 steps')}
                        </span>
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => void copyText('launch', launchSnippet)}
                        >
                          {copiedKey === 'launch' ? <Check size={13} /> : <Copy size={13} />}
                          {copiedKey === 'launch' ? tr('Copiato', 'Copied') : tr('Copia', 'Copy')}
                        </button>
                      </div>
                      <pre>
                        <code>{launchSnippet}</code>
                      </pre>
                      <div className="deploy-quickstart-head">
                        <span>{tr('Esempio chiamata API (POST /invoke)', 'Sample API call (POST /invoke)')}</span>
                        <button
                          type="button"
                          className="text-button"
                          onClick={() => void copyText('curl', curlSnippet)}
                        >
                          {copiedKey === 'curl' ? <Check size={13} /> : <Copy size={13} />}
                          {copiedKey === 'curl' ? tr('Copiato', 'Copied') : tr('Copia', 'Copy')}
                        </button>
                      </div>
                      <pre>
                        <code>{curlSnippet}</code>
                      </pre>
                    </div>
                  </>
                )
              )}

              <footer className="deploy-modal-footer">
                <span className="deploy-footer-note">
                  {tr(
                    'Include runtime Python headless, Dockerfile, compose, Swagger /docs.',
                    'Includes headless Python runtime, Dockerfile, compose, Swagger /docs.',
                  )}
                </span>
                <button
                  type="button"
                  className="primary-button"
                  disabled={downloading || loading}
                  onClick={() => void downloadBundle('docker')}
                >
                  {downloading ? <LoaderCircle size={15} className="spin" /> : <ArrowDownToLine size={15} />}
                  {tr('Scarica Snapshot Docker (.zip)', 'Download Docker Snapshot (.zip)')}
                </button>
              </footer>
            </div>
          )}

          {tab === 'python' && (
            <div className="deploy-section" role="tabpanel">
              {loading && !preview ? (
                <div className="deploy-loading">
                  <LoaderCircle size={16} className="spin" />
                  <span>{tr('Generazione codice Python…', 'Generating Python code…')}</span>
                </div>
              ) : (
                preview && (
                  <>
                    {preview.standalone_python.warnings.length === 0 ? (
                      <div className="deploy-security-note">
                        <ShieldCheck size={16} />
                        <span>
                          {tr(
                            'Tutti i nodi del Flowgraph sono compilati in Python puro senza dipendenza da AI Studio.',
                            'All Flowgraph nodes compile to pure Python with zero dependency on AI Studio.',
                          )}
                        </span>
                      </div>
                    ) : (
                      <div className="deploy-alert warning">
                        <AlertTriangle size={15} />
                        <div>
                          <strong>
                            {tr(
                              'Avvisi di compatibilità Python standalone',
                              'Standalone Python compatibility notices',
                            )}
                          </strong>
                          <ul>
                            {preview.standalone_python.warnings.map((warn, idx) => (
                              <li key={idx}>{warn}</li>
                            ))}
                          </ul>
                        </div>
                      </div>
                    )}

                    <div className="deploy-code-tabs" role="tablist">
                      {preview.standalone_python.files.map(file => (
                        <button
                          key={file.path}
                          type="button"
                          role="tab"
                          aria-selected={selectedFile?.path === file.path}
                          className={`deploy-code-tab ${selectedFile?.path === file.path ? 'active' : ''}`}
                          onClick={() => setActiveFile(file.path)}
                        >
                          {file.path}
                        </button>
                      ))}
                      {selectedFile && (
                        <button
                          type="button"
                          className="text-button deploy-copy-code"
                          onClick={() => void copyText(selectedFile.path, selectedFile.content)}
                        >
                          {copiedKey === selectedFile.path ? <Check size={13} /> : <Copy size={13} />}
                          {copiedKey === selectedFile.path
                            ? tr('Copiato', 'Copied')
                            : tr('Copia file', 'Copy file')}
                        </button>
                      )}
                    </div>

                    {selectedFile && (
                      <pre className="deploy-code-viewer">
                        <code>{selectedFile.content}</code>
                      </pre>
                    )}
                  </>
                )
              )}

              <footer className="deploy-modal-footer">
                <span className="deploy-footer-note">
                  {tr(
                    'Progetto Python pulito (zero dipendenza da raglab).',
                    'Clean Python project (zero dependency on raglab).',
                  )}
                </span>
                <button
                  type="button"
                  className="primary-button"
                  disabled={downloading || loading}
                  onClick={() => void downloadBundle('python')}
                >
                  {downloading ? <LoaderCircle size={15} className="spin" /> : <ArrowDownToLine size={15} />}
                  {tr('Scarica progetto Python (.zip)', 'Download Python project (.zip)')}
                </button>
              </footer>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
