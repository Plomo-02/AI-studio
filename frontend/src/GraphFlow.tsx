import { Check, CircleDashed, Pause, SkipForward, X } from 'lucide-react';
import type { Edge } from '@xyflow/react';
import type { FlowEdge } from './flowTypes';
import type { GraphPlan } from './graphTypes';
import type { Run } from './types';
import { useUIPreferences, type Locale } from './uiPreferences';

export const stateLabels: Record<string, string> = { running: 'In esecuzione', completed: 'Eseguito', failed: 'Errore', cancelled: 'Interrotto', skipped: 'Ramo inattivo', bypassed: 'Solo recupero', excluded: 'Fuori percorso', not_reached: 'Non raggiunto', passed: 'Dati trasferiti', inactive: 'Nessun trasferimento', not_selected: 'Risposta non scelta' };
export const stateLabelsEn: Record<string, string> = { running: 'Running', completed: 'Completed', failed: 'Failed', cancelled: 'Cancelled', skipped: 'Inactive branch', bypassed: 'Retrieval only', excluded: 'Excluded', not_reached: 'Not reached', passed: 'Data transferred', inactive: 'No transfer', not_selected: 'Answer not selected' };
export function getStateLabel(state: string, locale: Locale = 'en'): string {
  return (locale === 'it' ? stateLabels[state] : stateLabelsEn[state]) ?? state;
}
export function FlowIcon({ state, size = 13 }: { state?: string; size?: number }) {
  const Icon = state === 'failed' ? X : state === 'completed' || state === 'passed' ? Check : state === 'skipped' || state === 'bypassed' ? SkipForward : state === 'not_reached' ? Pause : CircleDashed;
  return <Icon size={size}/>;
}
export function flowEdgeId(e: { source: string; source_port: string; target: string; target_port: string }) { return `${e.source}.${e.source_port}-${e.target}.${e.target_port}`; }
export function displayEdges(edges: Edge[], run: Run | null | undefined, plan: GraphPlan | null, locale: Locale = 'en'): Edge[] {
  const states = new Map((run?.flow?.edges ?? []).map(e => [flowEdgeId(e), e]));
  return edges.map(edge => {
    const state = states.get(edge.id)?.status ?? (plan && (!plan.order.includes(edge.source) || !plan.order.includes(edge.target)) ? 'excluded' : undefined);
    const dim = state && state !== 'passed';
    return { ...edge, className: state ? `flow-edge-${state}` : '', ariaLabel: `${edge.source} → ${edge.target}${state ? ` · ${getStateLabel(state, locale)}` : ''}`, style: { ...edge.style, opacity: dim ? .28 : 1, strokeDasharray: dim ? '5 5' : undefined, strokeWidth: state === 'passed' ? 2.4 : 1.6 } };
  });
}
export function EdgeFlowDetails({ edge, onInspect }: { edge?: FlowEdge; onInspect: () => void }) {
  const { locale, tr } = useUIPreferences();
  if (!edge) return <small>{tr('Il trasferimento sarà verificato alla prossima esecuzione.', 'Transfer will be verified on the next run.')}</small>;
  return <div className={`edge-flow-details ${edge.status}`}><strong>{getStateLabel(edge.status, locale)}</strong><p>{edge.status === 'passed' ? tr('Il valore di questa uscita è stato passato all’ingresso collegato.', 'This output value was passed to the connected input.') : edge.status === 'not_selected' ? tr('Il ramo ha prodotto una risposta; il nodo di unione ha scelto l’altro ingresso.', 'This branch produced an answer; the merge node selected the other input.') : tr('Questa freccia non ha alimentato un nodo eseguito nella run selezionata.', 'This connection did not feed an executed node in the selected run.')}</p>{edge.target_input_artifact && <button className="secondary-button" onClick={onInspect}>{tr('Ispeziona dati ricevuti', 'Inspect received data')}</button>}</div>;
}
export function FlowLegend({ run }: { run: Run | null | undefined }) {
  const { tr } = useUIPreferences();
  return <div className="studio-flow-legend" aria-label={tr('Legenda flusso del Flowgraph', 'Flowgraph flow legend')}>{run?.flow ? <><strong>{tr('Flusso reale', 'Actual flow')} · run {run.run_id.slice(0, 8)}</strong><span>{tr('Linea piena: dati trasferiti · tratteggiata: ramo inattivo o escluso', 'Solid line: data transferred · dashed: inactive or excluded branch')}</span>{run.question && <small>{tr('Domanda della run', 'Run question')}: {run.question}</small>}</> : <><strong>{tr('Percorso previsto', 'Planned path')}</strong><span>{tr('Il Router decide il ramo durante l’esecuzione. La run mostrerà i trasferimenti reali.', 'The Router picks the branch during execution. The run will show actual transfers.')}</span></>}</div>;
}
