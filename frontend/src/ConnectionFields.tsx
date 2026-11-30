import { useState } from 'react';
import { Plus } from 'lucide-react';
import type { Connection } from '@xyflow/react';
import type { StudioFlowNode } from './GraphNode';

export function ConnectionFields({ nodes, disabled, onConnect }: { nodes: StudioFlowNode[]; disabled: boolean; onConnect: (connection: Connection) => void }) {
  const [source, setSource] = useState(''), [target, setTarget] = useState(''), [from, setFrom] = useState(''), [to, setTo] = useState('');
  const sourceNode = nodes.find(n => n.id === source), targetNode = nodes.find(n => n.id === target);
  const sourceType = sourceNode?.data.definition.outputs[from];
  const compatible = !!sourceType && sourceType === targetNode?.data.definition.inputs[to] && source !== target;
  return <details className="studio-wire-editor panel"><summary><Plus size={14}/>Aggiungi collegamento</summary><div>
    <label>Dal nodo<select aria-label="Nodo sorgente collegamento" disabled={disabled} value={source} onChange={e => { setSource(e.target.value); setFrom(''); }}><option value="">Sorgente…</option>{nodes.map(n => <option key={n.id} value={n.id}>{n.data.definition.label} · {n.id}</option>)}</select></label>
    <label>Uscita<select aria-label="Porta sorgente collegamento" disabled={disabled} value={from} onChange={e => setFrom(e.target.value)}><option value="">Porta…</option>{Object.entries(sourceNode?.data.definition.outputs ?? {}).map(([key, type]) => <option key={key} value={key}>{key} · {type}</option>)}</select></label>
    <label>Al nodo<select aria-label="Nodo destinazione collegamento" disabled={disabled} value={target} onChange={e => { setTarget(e.target.value); setTo(''); }}><option value="">Destinazione…</option>{nodes.filter(n => n.id !== source).map(n => <option key={n.id} value={n.id}>{n.data.definition.label} · {n.id}</option>)}</select></label>
    <label>Ingresso<select aria-label="Porta destinazione collegamento" disabled={disabled} value={to} onChange={e => setTo(e.target.value)}><option value="">Porta…</option>{Object.entries(targetNode?.data.definition.inputs ?? {}).map(([key, type]) => <option key={key} value={key}>{key} · {type}</option>)}</select></label>
    <button className="secondary-button" disabled={disabled || !compatible} onClick={() => onConnect({ source, target, sourceHandle: from, targetHandle: to })}><Plus size={14}/>Collega</button>
  </div><small>Il collegamento sostituisce l’eventuale freccia già presente sullo stesso ingresso. Per unire rami usa i nodi Unisci risultati, Seleziona risposta o Unisci strumenti.</small></details>;
}
