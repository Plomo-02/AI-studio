import { useMemo } from 'react';
import { Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { KnowledgeEdge, KnowledgeNode, KnowledgeTrace, KnowledgeView } from './knowledgeTypes';

type FlowNode = Node<{ item: KnowledgeNode; seed: boolean; visited: boolean; color: string }, 'knowledge'>;
const colors = ['#23856b', '#7763aa', '#bd793c', '#448aad', '#ad5c78', '#7b8642'];
function EntityNode({ data, selected }: NodeProps<FlowNode>) {
  return <div className={`knowledge-node ${data.seed ? 'seed' : data.visited ? 'visited' : ''} ${selected ? 'selected' : ''}`} style={{ borderLeftColor: data.color }}>
    <Handle type="target" position={Position.Left}/><small>{data.item.entity_type || data.item.kind}{data.seed ? ' · INGRESSO' : ''}</small><strong title={data.item.label}>{data.item.label}</strong><span>{data.item.mentions} menzioni · {data.item.chunk_ids.length} fonti</span><Handle type="source" position={Position.Right}/>
  </div>;
}
const nodeTypes = { knowledge: EntityNode };

export function KnowledgeCanvas({ view, trace, selected, onNode, onEdge }: {
  view: KnowledgeView; trace: KnowledgeTrace | null; selected: string | null;
  onNode: (node: KnowledgeNode) => void; onEdge: (edge: KnowledgeEdge) => void;
}) {
  const { nodes, edges } = useMemo(() => {
    const groups = [...new Set(view.nodes.map(n => n.community_id).filter(Boolean))];
    const seeds = new Set(trace?.seeds.map(s => s.id));
    const visited = new Set(trace?.visited_node_ids);
    const traversed = new Set(trace?.visited_edge_ids);
    const nodes: FlowNode[] = view.nodes.map((item, i) => ({ id: item.id, type: 'knowledge', zIndex: 10, position: view.positions[item.id] ?? { x: i % 6 * 200, y: Math.floor(i / 6) * 150 }, selected: selected === item.id, data: { item, seed: seeds.has(item.id), visited: visited.has(item.id), color: item.community_id ? colors[groups.indexOf(item.community_id) % colors.length] : '#97a59d' } }));
    const edges = view.edges.map(item => ({ id: item.id, source: item.source, target: item.target, label: item.kind, markerEnd: item.directed ? { type: MarkerType.ArrowClosed, color: traversed.has(item.id) ? '#d57c24' : '#a3b4aa' } : undefined, style: { stroke: selected === item.id ? '#171f1b' : traversed.has(item.id) ? '#d57c24' : '#bccbc2', strokeWidth: selected === item.id || traversed.has(item.id) ? 2.8 : 1 }, labelStyle: { fontSize: 9, fill: '#536258' }, labelBgStyle: { fill: '#f9fcf7', fillOpacity: .85 }, zIndex: traversed.has(item.id) ? 2 : 0 }));
    return { nodes, edges };
  }, [view, trace, selected]);
  return <div className="knowledge-canvas"><ReactFlow<FlowNode> key={view.summary.id} nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodeClick={(_, n) => onNode(n.data.item)} onEdgeClick={(_, e) => { const item = view.edges.find(item => item.id === e.id); if (item) onEdge(item); }} nodesDraggable={false} nodesConnectable={false} edgesReconnectable={false} elevateEdgesOnSelect={false} deleteKeyCode={null} minZoom={.1} maxZoom={2} fitView fitViewOptions={{ padding: .15 }} aria-label="Grafo di conoscenza"><Background gap={24} color="#d6e1d9"/><Controls showInteractive={false}/><MiniMap nodeColor={n => String(n.data.color)} pannable zoomable/></ReactFlow></div>;
}
