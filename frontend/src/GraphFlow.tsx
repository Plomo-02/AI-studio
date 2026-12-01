import { Check, CircleDashed, Pause, SkipForward, X } from 'lucide-react';
import type { Edge } from '@xyflow/react';
import type { FlowEdge } from './flowTypes';
import type { GraphPlan } from './graphTypes';
import type { Run } from './types';

export const stateLabels: Record<string, string> = { running: 'In esecuzione', completed: 'Eseguito', failed: 'Errore', cancelled: 'Interrotto', skipped: 'Ramo inattivo', bypassed: 'Solo recupero', excluded: 'Fuori percorso', not_reached: 'Non raggiunto', passed: 'Dati trasferiti', inactive: 'Nessun trasferimento', not_selected: 'Risposta non scelta' };
export function FlowIcon({ state, size = 13 }: { state?: string; size?: number }) {
  const Icon = state === 'failed' ? X : state === 'completed' || state === 'passed' ? Check : state === 'skipped' || state === 'bypassed' ? SkipForward : state === 'not_reached' ? Pause : CircleDashed;
  return <Icon size={size}/>;
}
export function flowEdgeId(e: { source: string; source_port: string; target: string; target_port: string }) { return `${e.source}.${e.source_port}-${e.target}.${e.target_port}`; }
export function displayEdges(edges: Edge[], run: Run | null | undefined, plan: GraphPlan | null): Edge[] {
  const states = new Map((run?.flow?.edges ?? []).map(e => [flowEdgeId(e), e]));
  return edges.map(edge => {
    const state = states.get(edge.id)?.status ?? (plan && (!plan.order.includes(edge.source) || !plan.order.includes(edge.target)) ? 'excluded' : undefined);
    const dim = state && state !== 'passed';
    return { ...edge, className: state ? `flow-edge-${state}` : '', ariaLabel: `${edge.source} → ${edge.target}${state ? ` · ${stateLabels[state] ?? state}` : ''}`, style: { ...edge.style, opacity: dim ? .28 : 1, strokeDasharray: dim ? '5 5' : undefined, strokeWidth: state === 'passed' ? 2.4 : 1.6 } };
  });
}
export function EdgeFlowDetails({ edge, onInspect }: { edge?: FlowEdge; onInspect: () => void }) {
  if (!edge) return <small>Il trasferimento sarà verificato alla prossima esecuzione.</small>;
  return <div className={`edge-flow-details ${edge.status}`}><strong>{stateLabels[edge.status] ?? edge.status}</strong><p>{edge.status === 'passed' ? 'Il valore di questa uscita è stato passato all’ingresso collegato.' : edge.status === 'not_selected' ? 'Il ramo ha prodotto una risposta; il nodo di unione ha scelto l’altro ingresso.' : 'Questa freccia non ha alimentato un nodo eseguito nella run selezionata.'}</p>{edge.target_input_artifact && <button className="secondary-button" onClick={onInspect}>Ispeziona dati ricevuti</button>}</div>;
}
export function FlowLegend({ run }: { run: Run | null | undefined }) {
  return <div className="studio-flow-legend" aria-label="Legenda flusso del Flowgraph">{run?.flow ? <><strong>Flusso reale · run {run.run_id.slice(0, 8)}</strong><span>Linea piena: dati trasferiti · tratteggiata: ramo inattivo o escluso</span><small>Domanda della run: {run.question}</small></> : <><strong>Percorso previsto</strong><span>Il Router decide il ramo durante l’esecuzione. La run mostrerà i trasferimenti reali.</span></>}</div>;
}
