import { ArrowDownToLine, LoaderCircle, Square } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { getStateLabel } from './GraphFlow';
import { useUIPreferences } from './uiPreferences';

export type LiveEvent = { sequence: number; timestamp: string; kind: string; node_id?: string; node_path?: string[]; configuration_node_path?: string[]; node_type?: string; operation?: string; tool?: string; model?: string; status?: string; step?: number; iteration?: number; accepted?: boolean; feedback?: string; error?: string; route?: string; diagnostics?: Record<string, unknown>; confidence?: number; run_id?: string; duration_ms?: number };
export function LiveTrace({ events, running, executionId, onCancel, onNode }: { events: LiveEvent[]; running: boolean; executionId: string; onCancel: () => void; onNode: (id: string, nodePath?: string[], configurationPath?: string[]) => void }) {
  const { locale, tr } = useUIPreferences();
  const labels: Record<string, string> = {
    execution_started: tr('Pipeline avviata', 'Pipeline started'),
    run_started: tr('Run creata', 'Run created'),
    node_started: tr('Nodo in esecuzione', 'Node started'),
    node_finished: tr('Nodo terminato', 'Node finished'),
    call_started: tr('Chiamata avviata', 'Call started'),
    call_finished: tr('Chiamata terminata', 'Call finished'),
    agent_step: tr('Passo agente', 'Agent step'),
    tool_started: tr('Strumento chiamato', 'Tool called'),
    tool_completed: tr('Strumento completato', 'Tool completed'),
    loop_iteration: tr('Nuova iterazione', 'Loop iteration'),
    loop_review: tr('Verifica iterazione', 'Loop review'),
    decision: tr('Decisione ricevuta', 'Decision received'),
    execution_finished: tr('Pipeline terminata', 'Pipeline finished'),
    execution_failed: tr('Errore di esecuzione', 'Execution failed'),
  };
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const selectedRoute = (event: LiveEvent) => event.route ?? (
    typeof event.diagnostics?.selected_route === 'string' ? event.diagnostics.selected_route : undefined
  );
  useEffect(() => { if (follow.current && log.current) log.current.scrollTop = log.current.scrollHeight; }, [events.length]);
  return <section className="panel live-trace" aria-label={tr('Trace e log della pipeline', 'Pipeline trace and logs')}><div className="studio-result-heading"><div><span className="eyebrow">{tr('TRACE E LOG', 'TRACE & LOGS')}</span><h2>{running ? <><LoaderCircle size={17} className="spin"/>{tr('Esecuzione in diretta', 'Live execution')}</> : tr('Registro dell’esecuzione', 'Execution log')}</h2><p>{tr('Eventi reali del motore, chiamate e cicli degli agenti.', 'Real engine events, API calls, and agent cycles.')}</p></div><div className="integration-actions">{running && <button type="button" className="secondary-button" onClick={onCancel}><Square size={13}/>{tr('Interrompi', 'Stop')}</button>}{executionId && <a className="secondary-button" href={`/api/executions/${executionId}/logs`} download><ArrowDownToLine size={14}/>{tr('Scarica log', 'Download log')}</a>}</div></div><div ref={log} onScroll={e => { follow.current = e.currentTarget.scrollHeight - e.currentTarget.scrollTop - e.currentTarget.clientHeight < 70; }} className="live-trace-events" role="log" aria-live="off">{events.map(event => <div className={`live-event ${event.status === 'failed' || event.kind === 'execution_failed' ? 'failed' : ''}`} key={event.sequence}><time>{new Date(event.timestamp).toLocaleTimeString(locale === 'it' ? 'it-IT' : 'en-US')}</time><strong>{labels[event.kind] ?? event.kind}</strong>{event.node_id && <button className="text-button" onClick={() => onNode(event.node_id!, event.node_path, event.configuration_node_path)}>{event.node_id}</button>}<span>{[event.operation, event.tool, event.model, event.step ? `${tr('passo', 'step')} ${event.step}` : null, event.iteration ? `${tr('ciclo', 'cycle')} ${event.iteration}` : null, event.accepted === true ? tr('approvata', 'approved') : event.accepted === false ? tr('da correggere', 'needs revision') : null, selectedRoute(event) ? `${tr('percorso', 'route')} ${selectedRoute(event)!.toUpperCase()}` : null, event.confidence != null ? `${Math.round(event.confidence * 100)}%` : null, event.status ? getStateLabel(event.status, locale) : null, event.duration_ms != null ? `${event.duration_ms.toFixed(0)} ms` : null].filter(Boolean).join(' · ')}</span>{(event.feedback || event.error) && <p>{event.feedback || event.error}</p>}</div>)}</div><small>{tr('Interrompi arresta la pipeline prima della prossima azione; una richiesta già inviata deve terminare.', 'Stop halts the pipeline before the next action; an in-flight request completes first.')}</small></section>;
}
