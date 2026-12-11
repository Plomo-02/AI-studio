import { useState, type DragEvent } from 'react';
import {
  BrainCircuit,
  ChevronDown,
  Database,
  Layers3,
  Network,
  Plus,
  Search,
  WandSparkles,
  Wrench,
  X,
} from 'lucide-react';
import type { NodeDefinition } from './graphTypes';
import type { StudioFlowNode } from './GraphNode';
import type { NodeDefinitionSummary } from './nodeLibrary';
import { useUIPreferences } from './uiPreferences';

const order = ['rag', 'query', 'results', 'agents', 'decisions', 'tools', 'pipeline'];
const icons = {
  rag: Network,
  query: WandSparkles,
  results: Layers3,
  agents: BrainCircuit,
  decisions: BrainCircuit,
  tools: Wrench,
  pipeline: Database,
};
const costs: Record<string, string> = {
  local: 'Locale',
  llm: 'Modello',
  rerank: 'Modello reranker',
  retrieval: 'Ricerca',
};

export function NodePalette({
  definitions,
  nodes,
  disabled,
  onAdd,
  savedDefinitions = [],
  onAddSaved,
}: {
  definitions: NodeDefinition[];
  nodes: StudioFlowNode[];
  disabled: boolean;
  onAdd: (kind: string) => void;
  savedDefinitions?: NodeDefinitionSummary[];
  onAddSaved?: (id: string) => void;
}) {
  const { locale, tr } = useUIPreferences();
  const [search, setSearch] = useState('');
  const [expanded, setExpanded] = useState<string | null>('rag');
  const term = search.trim().toLocaleLowerCase('it');
  const filtered = definitions.filter(d =>
    `${d.label} ${d.description} ${d.category_label ?? ''}`.toLocaleLowerCase('it').includes(term),
  );
  const savedFiltered = savedDefinitions.filter(d =>
    `${d.name} ${d.node_type}`.toLocaleLowerCase(locale).includes(term),
  );
  const groups = [...new Set([...order, ...definitions.map(d => d.category ?? 'pipeline')])];

  const handleDragStart = (event: DragEvent<HTMLButtonElement>, kind: string) => {
    if (disabled) {
      event.preventDefault();
      return;
    }
    event.dataTransfer.setData('application/reactflow', kind);
    event.dataTransfer.setData('text/plain', kind);
    event.dataTransfer.effectAllowed = 'move';
  };

  return (
    <aside className="studio-palette" aria-label="Libreria nodi per categoria">
      <div className="studio-palette-header">
        <span className="eyebrow">LIBRERIA NODI</span>
        <h2>Scegli un passaggio</h2>
        <p>Trascina sul canvas o clicca per aggiungere al centro della vista.</p>
      </div>
      <div className="node-library-search">
        <Search size={14} />
        <input
          aria-label="Cerca nella libreria nodi"
          placeholder="Cerca nodo…"
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
        {search && (
          <button type="button" aria-label="Svuota ricerca nodi" onClick={() => setSearch('')}>
            <X size={13} />
          </button>
        )}
      </div>
      <div className="node-library-groups">
        {groups.map(category => {
          const items = filtered.filter(d => (d.category ?? 'pipeline') === category);
          if (!items.length) return null;
          const label = items[0].category_label ?? 'Altri nodi';
          const Icon = icons[category as keyof typeof icons] ?? Layers3;
          const open = !!term || expanded === category;
          return (
            <section className="node-library-group" key={category} data-category={category}>
              <button
                type="button"
                className="node-category-toggle"
                aria-expanded={open}
                aria-controls={`node-category-${category}`}
                onClick={() => setExpanded(open ? null : category)}
              >
                <Icon size={16} />
                <strong>{label}</strong>
                <span>{items.length}</span>
                <ChevronDown size={14} />
              </button>
              <div id={`node-category-${category}`} className="node-library-items" hidden={!open}>
                {items.map(d => {
                  const count = nodes.filter(n => n.data.kind === d.type).length;
                  return (
                    <button
                      type="button"
                      className={`node-library-item ${count ? 'present' : ''}`}
                      key={d.type}
                      data-node-type={d.type}
                      aria-label={`Aggiungi ${d.label}`}
                      disabled={disabled}
                      draggable={!disabled}
                      onDragStart={e => handleDragStart(e, d.type)}
                      onClick={() => onAdd(d.type)}
                    >
                      <div>
                        <strong>{d.label}</strong>
                        <Plus size={14} />
                      </div>
                      <small>{d.description}</small>
                      <footer>
                        <span>{costs[d.cost] ?? d.cost}</span>
                        {count > 0 && <span>{count} nel Flowgraph</span>}
                      </footer>
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>
      {savedFiltered.length > 0 && (
        <section className="node-library-group" data-category="saved-agents">
          <div className="node-category-toggle">
            <BrainCircuit size={16} />
            <strong>{tr('Nodi salvati', 'Saved nodes')}</strong>
            <span>{savedFiltered.length}</span>
          </div>
          <div className="node-library-items">
            {savedFiltered.map(item => (
              <button
                type="button"
                className="node-library-item"
                key={item.id}
                aria-label={tr(`Aggiungi ${item.name}`, `Add ${item.name}`)}
                disabled={disabled}
                draggable={!disabled}
                onDragStart={event => {
                  event.dataTransfer.setData('application/node-library', item.id);
                  event.dataTransfer.effectAllowed = 'copy';
                }}
                onClick={() => onAddSaved?.(item.id)}
              >
                <div><strong>{item.name}</strong><Plus size={14} /></div>
                <small>{item.node_type} · {tr('revisione', 'revision')} {item.id.slice(0, 8)}</small>
              </button>
            ))}
          </div>
        </section>
      )}
      {!filtered.length && !savedFiltered.length && <p role="status">{tr('Nessun nodo trovato. Prova un altro termine.', 'No nodes found. Try another term.')}</p>}
      <small className="node-library-help">
        Trascina sul canvas o clicca per inserire al centro; collega poi le porte dello stesso colore.
      </small>
    </aside>
  );
}
