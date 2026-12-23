import { useMemo } from 'react';
import { Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, type Node, type NodeProps } from '@xyflow/react';
import type { KnowledgeEdge, KnowledgeNode, KnowledgeTrace, KnowledgeView } from './knowledgeTypes';
import { useUIPreferences } from './uiPreferences';

type FlowNode = Node<{ item: KnowledgeNode; seed: boolean; visited: boolean; color: string }, 'knowledge'>;
const colors = ['#23856b', '#7763aa', '#bd793c', '#448aad', '#ad5c78', '#7b8642'];

function EntityNode({ data, selected }: NodeProps<FlowNode>) {
  const { tr } = useUIPreferences();
  return (
    <div
      className={`knowledge-node ${data.seed ? 'seed' : data.visited ? 'visited' : ''} ${selected ? 'selected' : ''}`}
      style={{ borderLeftColor: data.color }}
    >
      <Handle type="target" position={Position.Left} />
      <small>
        {data.item.entity_type || data.item.kind}
        {data.seed ? tr(' · INGRESSO', ' · SEED') : ''}
      </small>
      <strong title={data.item.label}>{data.item.label}</strong>
      <span>
        {data.item.mentions} {tr('menzioni', 'mentions')} · {data.item.chunk_ids.length}{' '}
        {tr('fonti', 'sources')}
      </span>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { knowledge: EntityNode };

export function KnowledgeCanvas({
  view,
  trace,
  selected,
  onNode,
  onEdge,
}: {
  view: KnowledgeView;
  trace: KnowledgeTrace | null;
  selected: string | null;
  onNode: (node: KnowledgeNode) => void;
  onEdge: (edge: KnowledgeEdge) => void;
}) {
  const { tr } = useUIPreferences();
  const { nodes, edges } = useMemo(() => {
    const groups = [...new Set(view.nodes.map(n => n.community_id).filter(Boolean))];
    const seeds = new Set(trace?.seeds.map(s => s.id));
    const visited = new Set(trace?.visited_node_ids);
    const traversed = new Set(trace?.visited_edge_ids);
    const nodes: FlowNode[] = view.nodes.map((item, i) => ({
      id: item.id,
      type: 'knowledge',
      zIndex: 10,
      position: view.positions[item.id] ?? { x: (i % 6) * 200, y: Math.floor(i / 6) * 150 },
      selected: selected === item.id,
      data: {
        item,
        seed: seeds.has(item.id),
        visited: visited.has(item.id),
        color: item.community_id ? colors[groups.indexOf(item.community_id) % colors.length] : '#97a59d',
      },
    }));
    const edges = view.edges.map(item => ({
      id: item.id,
      source: item.source,
      target: item.target,
      label: item.kind,
      markerEnd: item.directed
        ? { type: MarkerType.ArrowClosed, color: traversed.has(item.id) ? '#d57c24' : 'var(--line-strong, #a3b4aa)' }
        : undefined,
      style: {
        stroke: selected === item.id ? 'var(--ink, #171f1b)' : traversed.has(item.id) ? '#d57c24' : 'var(--line-strong, #bccbc2)',
        strokeWidth: selected === item.id || traversed.has(item.id) ? 2.8 : 1,
      },
      labelStyle: { fontSize: 9, fill: 'var(--muted, #536258)' },
      labelBgStyle: { fill: 'var(--surface, #f9fcf7)', fillOpacity: 0.85 },
      zIndex: traversed.has(item.id) ? 2 : 0,
    }));
    return { nodes, edges };
  }, [view, trace, selected]);
  return (
    <div className="knowledge-canvas">
      <ReactFlow<FlowNode>
        key={view.summary.id}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodeClick={(_, n) => onNode(n.data.item)}
        onEdgeClick={(_, e) => {
          const item = view.edges.find(entry => entry.id === e.id);
          if (item) onEdge(item);
        }}
        nodesDraggable={false}
        nodesConnectable={false}
        edgesReconnectable={false}
        elevateEdgesOnSelect={false}
        deleteKeyCode={null}
        minZoom={0.1}
        maxZoom={2}
        fitView
        fitViewOptions={{ padding: 0.15 }}
        aria-label={tr('Grafo di conoscenza', 'Knowledge graph')}
      >
        <Background gap={24} color="var(--line, #d6e1d9)" />
        <Controls showInteractive={false} />
        <MiniMap nodeColor={n => String(n.data.color)} pannable zoomable />
      </ReactFlow>
    </div>
  );
}
