import { findBindingIssues, strategyBindingOptions, unboundRequiredInnerInputs, type StrategyEndpoint } from './strategyBindings';
import { useUIPreferences } from './uiPreferences';
import { effectiveNodeDefinition } from './graphTypes';
import type { Graph, NodeDefinition } from './graphTypes';

const endpointKey = (endpoint: StrategyEndpoint | undefined) => endpoint ? `${endpoint.node_id}\u0000${endpoint.port}` : '';
const parseEndpoint = (value: string): StrategyEndpoint | undefined => {
  if (!value) return undefined;
  const [node_id, port] = value.split('\u0000');
  return node_id && port ? { node_id, port } : undefined;
};

export function StrategyBindingsPanel({
  owner,
  graph,
  definitions,
  mode = 'agent',
  onChange,
  onAnswerNode,
  disabled,
}: {
  owner: { type: string; parameters: Record<string, unknown> };
  graph: Graph;
  definitions: NodeDefinition[];
  mode?: 'agent' | 'repeat';
  onChange: (key: string, value: unknown) => void;
  onAnswerNode?: (nodeId: string) => void;
  disabled: boolean;
}) {
  const { tr } = useUIPreferences();
  const definition = definitions.find(item => item.type === owner.type);
  if (!definition) return null;
  const ports = effectiveNodeDefinition(definition, owner.parameters);
  const inputKey = mode === 'repeat' ? 'inputs' : 'strategy_inputs';
  const outputKey = mode === 'repeat' ? 'outputs' : 'strategy_outputs';
  const inputs = (owner.parameters[inputKey] ?? {}) as Record<string, StrategyEndpoint>;
  const outputs = (owner.parameters[outputKey] ?? {}) as Record<string, StrategyEndpoint>;
  const fields = Array.isArray(owner.parameters.output_fields) ? owner.parameters.output_fields : [];
  const requiredOutputs = mode === 'repeat' ? [] : [...new Set(['answer', ...fields.flatMap(field =>
    field && typeof field === 'object' && typeof (field as { name?: unknown }).name === 'string'
      ? [(field as { name: string }).name]
      : [],
  )])];
  const outputNames = mode === 'repeat'
    ? Object.keys(ports.outputs)
    : [...new Set([...requiredOutputs, ...['query', 'evidence'].filter(name => ports.outputs[name])])];
  const stateInput = owner.parameters.state_input as StrategyEndpoint | undefined;
  const innerInputs = unboundRequiredInnerInputs(
    graph,
    definitions,
    mode === 'repeat' && stateInput ? { ...inputs, state: stateInput } : inputs,
  );
  const issues = findBindingIssues({
    graph,
    definitions,
    outerInputs: ports.inputs,
    outerOutputs: ports.outputs,
    inputs,
    outputs,
    requiredOutputs,
  });

  function update(key: string, name: string, endpoint?: StrategyEndpoint) {
    const current = { ...((owner.parameters[key] ?? {}) as Record<string, StrategyEndpoint>) };
    if (endpoint) current[name] = endpoint;
    else delete current[name];
    onChange(key, current);
    if (key === 'strategy_outputs' && name === 'answer' && endpoint) onAnswerNode?.(endpoint.node_id);
  }

  const renderBinding = (direction: 'input' | 'output', name: string, type: string) => {
    const key = direction === 'input' ? inputKey : outputKey;
    const current = direction === 'input' ? inputs[name] : outputs[name];
    const options = strategyBindingOptions(direction, name, type, graph, definitions);
    const issue = issues.find(item => item.name === name && item.kind.includes(direction));
    return (
      <label className="strategy-binding-row" key={`${direction}-${name}`}>
        <span>{name} <small>{type}</small></span>
        <select
          aria-label={`${direction === 'input' ? tr('Associa ingresso', 'Bind input') : tr('Associa uscita', 'Bind output')} ${name}`}
          value={endpointKey(current)}
          disabled={disabled}
          onChange={event => update(key, name, parseEndpoint(event.target.value))}
        >
          <option value="">{tr('Seleziona un passaggio…', 'Select a step…')}</option>
          {options.map(option => (
            <option key={`${option.nodeId}.${option.port}`} value={`${option.nodeId}\u0000${option.port}`}>
              {option.nodeId}.{option.port}
            </option>
          ))}
        </select>
        {issue && <small className="strategy-binding-error">{tr('Binding mancante o incompatibile', 'Missing or incompatible binding')}</small>}
      </label>
    );
  };

  const renderSpecialEndpoint = (name: 'state_input' | 'state_output' | 'continue_output', direction: 'input' | 'output', type: string) => {
    const current = owner.parameters[name] as StrategyEndpoint | undefined;
    const options = strategyBindingOptions(direction, name, type, graph, definitions);
    return (
      <label className="strategy-binding-row" key={name}>
        <span>{name} <small>{type}</small></span>
        <select
          aria-label={`${tr('Associa endpoint', 'Bind endpoint')} ${name}`}
          value={endpointKey(current)}
          disabled={disabled}
          onChange={event => onChange(name, parseEndpoint(event.target.value) ?? null)}
        >
          <option value="">{tr('Seleziona un passaggio…', 'Select a step…')}</option>
          {options.map(option => (
            <option key={`${option.nodeId}.${option.port}`} value={`${option.nodeId}\u0000${option.port}`}>
              {option.nodeId}.{option.port}
            </option>
          ))}
        </select>
        {!current && <small className="strategy-binding-error">{tr('Binding richiesto', 'Binding required')}</small>}
        {current && !options.some(option => option.nodeId === current.node_id && option.port === current.port) && (
          <small className="strategy-binding-error">{tr('Endpoint incompatibile', 'Incompatible endpoint')}</small>
        )}
      </label>
    );
  };

  return (
    <section className="strategy-bindings" aria-label={mode === 'repeat'
      ? tr('Binding corpo Ripeti', 'Repeat body bindings')
      : tr('Ingressi e uscite strategia', 'Strategy inputs and outputs')}>
      <div>
        <strong>{mode === 'repeat' ? tr('Input del corpo', 'Body inputs') : tr('Ingressi esterni', 'External inputs')}</strong>
        {Object.entries(ports.inputs)
          .filter(([name]) => mode !== 'repeat' || name !== 'state')
          .map(([name, type]) => renderBinding('input', name, type))}
      </div>
      <div>
        <strong>{mode === 'repeat' ? tr('Output del corpo', 'Body outputs') : tr('Uscite esterne', 'External outputs')}</strong>
        {outputNames.map(name => ports.outputs[name] && renderBinding('output', name, ports.outputs[name]))}
      </div>
      {mode === 'repeat' && (
        <div>
          <strong>{tr('Stato e condizione di uscita', 'State and exit condition')}</strong>
          {renderSpecialEndpoint('state_input', 'input', 'Data')}
          {renderSpecialEndpoint('state_output', 'output', 'Data')}
          {renderSpecialEndpoint('continue_output', 'output', 'Boolean')}
          <small>{tr('Stato JSON al passaggio successivo; continua quando continue_output è true.', 'JSON state for the next iteration; continue while continue_output is true.')}</small>
        </div>
      )}
      {!graph.nodes.length && <small>{tr('Aggiungi passaggi interni per creare i binding.', 'Add inner steps to create bindings.')}</small>}
      {innerInputs.length > 0 && (
        <p role="status">
          {tr('Associa gli ingressi richiesti: ', 'Bind required inputs: ')}
          {innerInputs.map(endpoint => `${endpoint.node_id}.${endpoint.port}`).join(', ')}
        </p>
      )}
      {issues.some(issue => issue.kind === 'missing-output' && issue.name === 'answer') && (
        <p role="status">{tr('Associa answer al nodo risultato interno per completare la strategia.', 'Bind answer to the inner result node to complete the strategy.')}</p>
      )}
    </section>
  );
}
