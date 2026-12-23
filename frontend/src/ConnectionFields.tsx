import { useState } from 'react';
import { Plus } from 'lucide-react';
import type { Connection } from '@xyflow/react';
import type { StudioFlowNode } from './GraphNode';
import { compatiblePortTypes } from './graphTypes';
import { useUIPreferences } from './uiPreferences';

export function ConnectionFields({ nodes, disabled, onConnect }: { nodes: StudioFlowNode[]; disabled: boolean; onConnect: (connection: Connection) => void }) {
  const { tr } = useUIPreferences();
  const [source, setSource] = useState(''), [target, setTarget] = useState(''), [from, setFrom] = useState(''), [to, setTo] = useState('');
  const sourceNode = nodes.find(n => n.id === source), targetNode = nodes.find(n => n.id === target);
  const sourceType = sourceNode?.data.definition.outputs[from];
  const targetType = targetNode?.data.definition.inputs[to];
  const compatible = !!sourceType && !!targetType && compatiblePortTypes(sourceType, targetType) && source !== target;
  return <details className="studio-wire-editor panel"><summary><Plus size={14}/>{tr('Aggiungi collegamento', 'Add connection')}</summary><div>
    <label>{tr('Dal nodo', 'From node')}<select aria-label={tr('Nodo sorgente collegamento', 'Connection source node')} disabled={disabled} value={source} onChange={e => { setSource(e.target.value); setFrom(''); }}><option value="">{tr('Sorgente…', 'Source…')}</option>{nodes.map(n => <option key={n.id} value={n.id}>{n.data.definition.label} · {n.id}</option>)}</select></label>
    <label>{tr('Uscita', 'Output')}<select aria-label={tr('Porta sorgente collegamento', 'Connection source port')} disabled={disabled} value={from} onChange={e => setFrom(e.target.value)}><option value="">{tr('Porta…', 'Port…')}</option>{Object.entries(sourceNode?.data.definition.outputs ?? {}).map(([key, type]) => <option key={key} value={key}>{key} · {type}</option>)}</select></label>
    <label>{tr('Al nodo', 'To node')}<select aria-label={tr('Nodo destinazione collegamento', 'Connection target node')} disabled={disabled} value={target} onChange={e => { setTarget(e.target.value); setTo(''); }}><option value="">{tr('Destinazione…', 'Target…')}</option>{nodes.filter(n => n.id !== source).map(n => <option key={n.id} value={n.id}>{n.data.definition.label} · {n.id}</option>)}</select></label>
    <label>{tr('Ingresso', 'Input')}<select aria-label={tr('Porta destinazione collegamento', 'Connection target port')} disabled={disabled} value={to} onChange={e => setTo(e.target.value)}><option value="">{tr('Porta…', 'Port…')}</option>{Object.entries(targetNode?.data.definition.inputs ?? {}).map(([key, type]) => <option key={key} value={key}>{key} · {type}</option>)}</select></label>
    <button className="secondary-button" disabled={disabled || !compatible} onClick={() => onConnect({ source, target, sourceHandle: from, targetHandle: to })}><Plus size={14}/>{tr('Collega', 'Connect')}</button>
  </div><small>{tr('Il collegamento sostituisce l’eventuale freccia già presente sullo stesso ingresso. Per unire rami usa i nodi Unisci fonti (Merge), Unisci rami risposta o Unisci strumenti.', 'Connecting replaces any existing wire on the same input. To combine branches, use Merge Evidence, Merge Answer Branches, or Merge Tools nodes.')}</small></details>;
}
