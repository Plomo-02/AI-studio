import { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, Check, Copy, FileText, LoaderCircle, Printer, X } from 'lucide-react';
import { api } from './api';
import type { Graph } from './graphTypes';
import { useUIPreferences, type Locale } from './uiPreferences';

export function buildTechnicalExportRequest(params: {
  graph: Graph;
  indexId?: string | null;
  name: string;
  conversationId?: string | null;
  runId?: string | null;
  generate: boolean;
  maxCalls: number;
  maxTokens: number;
  includeLastRun: boolean;
  locale?: Locale;
}) {
  return {
    graph: params.graph,
    index_id: params.indexId || null,
    name: params.name,
    conversation_id: params.conversationId || null,
    generate: params.generate,
    max_api_calls: params.maxCalls,
    max_estimated_tokens: params.maxTokens,
    include_last_run: params.includeLastRun,
    run_id: params.includeLastRun ? (params.runId || null) : null,
    locale: params.locale ?? 'en',
  };
}

export function TechnicalExport({
  graph,
  indexId,
  name,
  conversationId,
  runId,
  generate,
  maxCalls,
  maxTokens,
  disabled,
  openSignal,
  hideTrigger = false,
  includeLastRunDefault = false,
}: {
  graph: Graph;
  indexId?: string | null;
  name: string;
  conversationId?: string | null;
  runId?: string | null;
  generate: boolean;
  maxCalls: number;
  maxTokens: number;
  disabled: boolean;
  openSignal?: number;
  hideTrigger?: boolean;
  includeLastRunDefault?: boolean;
}) {
  const { locale, tr } = useUIPreferences();
  const [value, setValue] = useState<{ markdown: string; filename: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [includeLastRun, setIncludeLastRun] = useState(includeLastRunDefault);
  const [copied, setCopied] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const copyTimer = useRef<number | null>(null);
  const lastSignalRef = useRef(0);

  useEffect(() => () => {
    if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
  }, []);

  useEffect(() => {
    const element = dialog.current;
    if ((busy || value || error) && element && !element.open) {
      element.showModal();
    }
  }, [busy, value, error]);

  function resetState() {
    if (copyTimer.current !== null) {
      window.clearTimeout(copyTimer.current);
      copyTimer.current = null;
    }
    setValue(null);
    setError('');
    setCopied(false);
  }

  function close() {
    dialog.current?.close();
    resetState();
  }

  async function prepare(nextIncludeLastRun = includeLastRun) {
    setBusy(true);
    setError('');
    setCopied(false);
    try {
      const result = await api<{ markdown: string; filename: string }>(
        '/api/graphs/technical-export',
        buildTechnicalExportRequest({
          graph,
          indexId,
          name,
          conversationId,
          runId,
          generate,
          maxCalls,
          maxTokens,
          includeLastRun: nextIncludeLastRun,
          locale,
        }),
      );
      setValue(result);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function toggleLastRun(checked: boolean) {
    setIncludeLastRun(checked);
    if (dialog.current?.open || value) {
      void prepare(checked);
    }
  }

  const prepareRef = useRef(prepare);
  prepareRef.current = prepare;

  useEffect(() => {
    if (openSignal && openSignal > lastSignalRef.current) {
      lastSignalRef.current = openSignal;
      void prepareRef.current();
    }
  }, [openSignal]);

  function download() {
    if (!value) return;
    const url = URL.createObjectURL(new Blob([value.markdown], { type: 'text/markdown;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = value.filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function copyMarkdown() {
    if (!value) return;
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error(tr('Appunti non disponibili', 'Clipboard unavailable'));
      }
      await navigator.clipboard.writeText(value.markdown);
      setCopied(true);
      setError('');
      if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
      copyTimer.current = window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
      setError(
        tr(
          'Impossibile copiare negli appunti. Usa Scarica file o seleziona il testo manualmente.',
          'Unable to copy to clipboard. Use Download file or select the text manually.',
        ),
      );
    }
  }

  function print() {
    if (!value) return;
    const popup = window.open('', '_blank');
    if (!popup) {
      setError(
        tr(
          'Il browser ha bloccato la finestra di stampa. Consenti le finestre di AI Studio e riprova.',
          'Your browser blocked the print popup. Allow popups for AI Studio and try again.',
        ),
      );
      return;
    }
    popup.opener = null;
    popup.document.title = `${tr('Scheda tecnica', 'Technical Sheet')} · ${name}`;
    const style = popup.document.createElement('style');
    style.textContent =
      '@page{margin:18mm}body{font:11pt/1.5 system-ui;color:#152642}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:10pt/1.55 ui-monospace,monospace}';
    popup.document.head.append(style);
    const content = popup.document.createElement('pre');
    content.textContent = value.markdown;
    popup.document.body.append(content);
    popup.print();
  }

  return (
    <>
      {!hideTrigger && (
        <button type="button" className="secondary-button" disabled={disabled || busy} onClick={() => prepare()}>
          {busy ? <LoaderCircle size={14} className="spin" /> : <FileText size={14} />}
          {tr('Scheda tecnica', 'Technical Sheet')}
        </button>
      )}
      <dialog className="technical-dialog" ref={dialog} onCancel={resetState}>
        <header>
          <div>
            <span className="eyebrow">{tr('PASSAGGIO AL CODING AGENT', 'CODING AGENT HANDOFF')}</span>
            <h2>{tr('Scheda tecnica della pipeline', 'Pipeline Technical Sheet')}</h2>
          </div>
          <button type="button" aria-label={tr('Chiudi scheda tecnica', 'Close technical sheet')} onClick={close}>
            <X size={19} />
          </button>
        </header>
        <p>
          {tr(
            'Include nodi, prompt, parametri, collegamenti, indici, tool e contratti di esecuzione. Le credenziali dei servizi restano nel workspace.',
            'Includes nodes, prompts, parameters, connections, indexes, tools, and execution contracts. Service credentials stay inside your workspace.',
          )}
        </p>
        <label className="studio-checkbox">
          <input
            type="checkbox"
            checked={includeLastRun && Boolean(runId)}
            disabled={busy || !runId}
            onChange={e => toggleLastRun(e.target.checked)}
          />
          {tr('Includi riepilogo ultima run', 'Include last run summary')}
        </label>
        {busy && (
          <p role="status">
            <LoaderCircle size={14} className="spin" />{' '}
            {tr('Generazione scheda tecnica…', 'Generating technical sheet…')}
          </p>
        )}
        {error && <p role="alert">{error}</p>}
        {value && (
          <>
            <div className="integration-actions">
              <button type="button" className="primary-button" onClick={download}>
                <ArrowDownToLine size={14} />
                {tr('Scarica file per coding agent', 'Download file for coding agent')}
              </button>
              <button type="button" className="secondary-button" onClick={copyMarkdown}>
                {copied ? <Check size={14} /> : <Copy size={14} />}
                {copied ? tr('Copiato', 'Copied') : tr('Copia Markdown', 'Copy Markdown')}
              </button>
              <button type="button" className="secondary-button" onClick={print}>
                <Printer size={14} />
                {tr('Stampa / Salva PDF', 'Print / Save PDF')}
              </button>
            </div>
            <pre>{value.markdown}</pre>
          </>
        )}
      </dialog>
    </>
  );
}
