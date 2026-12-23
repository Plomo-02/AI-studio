import type { Edge } from '@xyflow/react';
import { ApiError } from './api';
import { displayEdges, flowEdgeId, getStateLabel } from './GraphFlow';
import { graphSemanticSignature, type Graph, type GraphPlan, type GraphPlanError } from './graphTypes';
import type { LiveEvent } from './LiveTrace';
import type { Run } from './types';
import type { Locale } from './uiPreferences';

export type LiveNodeStatus =
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'skipped'
  | 'bypassed'
  | 'excluded'
  | 'not_reached';

export type ProjectedNodeState = {
  status?: LiveNodeStatus;
  step?: number;
  iteration?: number;
  maxIterations?: number;
  activeTool?: string;
  operation?: string;
  route?: string;
  order?: number;
  duration?: number;
  reason?: string;
};

export type LiveEdgeState = 'traversed' | 'skipped' | 'failed' | 'inactive' | 'excluded';

export type ProjectedEdge = Edge & {
  liveState?: LiveEdgeState;
  active?: boolean;
};

const VALID_STATUSES = new Set<LiveNodeStatus>([
  'running',
  'completed',
  'failed',
  'cancelled',
  'skipped',
  'bypassed',
  'excluded',
  'not_reached',
]);

function asNodeStatus(value: string | undefined): LiveNodeStatus | undefined {
  return value && VALID_STATUSES.has(value as LiveNodeStatus) ? (value as LiveNodeStatus) : undefined;
}

/** Project runtime node badges and statuses from live events or a persisted run overlay. */
export function projectNodeStates(params: {
  nodes: { id: string }[];
  liveEvents: LiveEvent[];
  running: boolean;
  displayedRun: Run | null | undefined;
  plan: GraphPlan | null;
}): Record<string, ProjectedNodeState> {
  const { nodes, liveEvents, running, displayedRun, plan } = params;
  const result: Record<string, ProjectedNodeState> = {};

  if (running) {
    let nextOrder = 1;
    for (const event of liveEvents) {
      if (event.kind === 'execution_finished' || event.kind === 'execution_failed') {
        const terminal: LiveNodeStatus =
          event.kind === 'execution_failed'
            ? 'failed'
            : event.status === 'cancelled'
              ? 'cancelled'
              : 'completed';
        for (const state of Object.values(result)) {
          if (state.status === 'running') {
            state.status = terminal;
            state.activeTool = undefined;
            state.operation = undefined;
            if (event.error) state.reason = event.error;
          }
        }
        continue;
      }

      const id = event.node_id;
      if (!id) continue;
      const entry = (result[id] ??= {});

      switch (event.kind) {
        case 'node_started':
          entry.status = 'running';
          entry.order = entry.order ?? nextOrder++;
          entry.reason = undefined;
          break;
        case 'agent_step':
          if (typeof event.step === 'number') entry.step = event.step;
          break;
        case 'loop_iteration':
          if (typeof event.iteration === 'number') entry.iteration = event.iteration;
          if (typeof (event as LiveEvent & { max_iterations?: number }).max_iterations === 'number') {
            entry.maxIterations = (event as LiveEvent & { max_iterations?: number }).max_iterations;
          }
          break;
        case 'loop_review':
          if (typeof event.iteration === 'number') entry.iteration = event.iteration;
          entry.activeTool = undefined;
          entry.operation = undefined;
          break;
        case 'tool_started':
          if (event.tool) entry.activeTool = event.tool;
          break;
        case 'tool_completed':
          if (!event.tool || entry.activeTool === event.tool) entry.activeTool = undefined;
          break;
        case 'call_started':
          if (event.operation) entry.operation = event.operation;
          break;
        case 'call_finished':
          entry.operation = undefined;
          break;
        case 'decision':
          if (event.route) entry.route = event.route;
          break;
        case 'node_finished':
          entry.status = asNodeStatus(event.status) ?? 'completed';
          entry.duration = event.duration_ms;
          entry.reason = event.error;
          entry.activeTool = undefined;
          entry.operation = undefined;
          break;
      }
    }
  }

  const validPlan = plan && plan.valid !== false ? plan : null;
  for (const node of nodes) {
    if (running) {
      if (!result[node.id] && validPlan && !validPlan.order.includes(node.id)) {
        result[node.id] = { status: 'excluded' };
      }
      continue;
    }

    const traceEvent = displayedRun?.trace.find(e => e.node_id === node.id);
    const flowStatus = asNodeStatus(displayedRun?.flow?.node_states[node.id]);
    const traceStatus = asNodeStatus(traceEvent?.status);
    const excludedStatus = validPlan && !validPlan.order.includes(node.id) ? 'excluded' : undefined;
    const status = flowStatus ?? traceStatus ?? excludedStatus;

    result[node.id] = {
      status,
      order: traceEvent?.sequence,
      duration: traceEvent?.duration_ms,
      reason:
        traceEvent?.error ??
        (typeof traceEvent?.diagnostics?.reason === 'string' ? traceEvent.diagnostics.reason : undefined),
    };
  }

  return result;
}

/** Project animated edge traversal states during live runs or persisted run overlays. */
export function projectLiveEdges(params: {
  edges: Edge[];
  nodeStates: Record<string, ProjectedNodeState>;
  running: boolean;
  displayedRun: Run | null | undefined;
  plan: GraphPlan | null;
  locale?: Locale;
}): ProjectedEdge[] {
  const { edges, nodeStates, running, displayedRun, plan, locale = 'en' } = params;
  const validPlan = plan && plan.valid !== false ? plan : null;

  if (!running) {
    const runEdgeMap = new Map((displayedRun?.flow?.edges ?? []).map(e => [flowEdgeId(e), e]));
    return displayEdges(edges, displayedRun, validPlan, locale).map(edge => {
      const flowStatus = runEdgeMap.get(edge.id)?.status;
      const liveState: LiveEdgeState =
        flowStatus === 'passed'
          ? 'traversed'
          : flowStatus === 'excluded'
            ? 'excluded'
            : flowStatus
              ? 'skipped'
              : edge.className === 'flow-edge-excluded'
                ? 'excluded'
                : 'inactive';
      return { ...edge, animated: false, active: false, liveState };
    });
  }

  return edges.map(edge => {
    if (validPlan && (!validPlan.order.includes(edge.source) || !validPlan.order.includes(edge.target))) {
      return {
        ...edge,
        animated: false,
        active: false,
        liveState: 'excluded',
        className: 'flow-edge-excluded',
        ariaLabel: `${edge.source} → ${edge.target} · ${getStateLabel('excluded', locale)}`,
        style: { ...edge.style, opacity: 0.28, strokeDasharray: '5 5', strokeWidth: 1.6 },
      };
    }

    const src = nodeStates[edge.source];
    const dst = nodeStates[edge.target];

    const routeBlocked =
      src?.route &&
      ((src.route === 'a' && edge.sourceHandle === 'route_b') ||
        (src.route === 'b' && edge.sourceHandle === 'route_a'));

    if (routeBlocked || src?.status === 'skipped' || dst?.status === 'skipped') {
      return {
        ...edge,
        animated: false,
        active: false,
        liveState: 'skipped',
        className: 'flow-edge-inactive',
        ariaLabel: `${edge.source} → ${edge.target} · ${getStateLabel('skipped', locale)}`,
        style: { ...edge.style, opacity: 0.28, strokeDasharray: '5 5', strokeWidth: 1.6 },
      };
    }

    if (src?.status === 'failed') {
      return {
        ...edge,
        animated: false,
        active: false,
        liveState: 'failed',
        className: 'flow-edge-live-failed',
        ariaLabel: `${edge.source} → ${edge.target} · ${getStateLabel('failed', locale)}`,
        style: { ...edge.style, opacity: 0.75, strokeWidth: 2 },
      };
    }

    if (src?.status === 'completed' || src?.status === 'bypassed') {
      if (dst?.status === 'failed') {
        return {
          ...edge,
          animated: false,
          active: false,
          liveState: 'failed',
          className: 'flow-edge-live-failed',
          ariaLabel: `${edge.source} → ${edge.target} · ${getStateLabel('failed', locale)}`,
          style: { ...edge.style, opacity: 0.9, strokeWidth: 2.2 },
        };
      }
      if (dst?.status === 'cancelled') {
        return {
          ...edge,
          animated: false,
          active: false,
          liveState: 'inactive',
          className: 'flow-edge-inactive',
          ariaLabel: `${edge.source} → ${edge.target} · ${getStateLabel('cancelled', locale)}`,
          style: { ...edge.style, opacity: 0.45, strokeWidth: 1.8 },
        };
      }
      const isActivelyFeeding = dst?.status === 'running' || !dst?.status;
      return {
        ...edge,
        animated: true,
        active: isActivelyFeeding,
        liveState: 'traversed',
        className: isActivelyFeeding ? 'flow-edge-live-active' : 'flow-edge-live-traversed',
        ariaLabel: `${edge.source} → ${edge.target} · ${isActivelyFeeding ? (locale === 'it' ? 'Flusso attivo' : 'Active flow') : getStateLabel('passed', locale)}`,
        style: { ...edge.style, opacity: 1, strokeDasharray: undefined, strokeWidth: isActivelyFeeding ? 2.8 : 2.4 },
      };
    }

    return {
      ...edge,
      animated: false,
      active: false,
      liveState: 'inactive',
      className: '',
      ariaLabel: `${edge.source} → ${edge.target}`,
      style: { ...edge.style, opacity: 0.85, strokeDasharray: undefined, strokeWidth: 1.6 },
    };
  });
}

/** Detect whether semantic graph parameters/wiring or generation mode changed relative to the overlaid run. */
export function isRunOverlayModified(
  graph: Graph,
  displayedRun: Run | null | undefined,
  activePlan: GraphPlan | null,
  generate: boolean,
): boolean {
  if (!displayedRun) return false;
  if (displayedRun.generation_enabled != null && displayedRun.generation_enabled !== generate) {
    return true;
  }
  if (activePlan?.valid && activePlan.graph_hash) {
    if (displayedRun.graph_hash && displayedRun.graph_hash !== activePlan.graph_hash) {
      return true;
    }
    const refsChanged = Object.entries(activePlan.index_refs ?? {}).some(
      ([node, id]) => (displayedRun.flow?.index_refs?.[node] ?? displayedRun.index_id) !== id,
    );
    return refsChanged;
  }
  if (displayedRun.graph) {
    return graphSemanticSignature(graph) !== graphSemanticSignature(displayedRun.graph);
  }
  return Boolean(activePlan && !activePlan.valid);
}

/** Normalize validation errors whether returned from HTTP 200 plan.errors or a 422 ApiError. */
export function normalizePlanValidationErrors(
  plan: GraphPlan | null,
  validationError: unknown,
): GraphPlanError[] {
  if (plan?.errors && plan.errors.length > 0) {
    return plan.errors;
  }
  if (validationError instanceof ApiError) {
    const detail = validationError.detail;
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      const maybeErrors = (detail as { errors?: unknown }).errors;
      if (Array.isArray(maybeErrors)) {
        return maybeErrors.filter(
          (item): item is GraphPlanError =>
            Boolean(item && typeof item === 'object' && typeof (item as GraphPlanError).message === 'string'),
        );
      }
    }
    return [{ code: 'validation_error', message: validationError.message, node_id: null }];
  }
  if (typeof validationError === 'string' && validationError.trim()) {
    return [{ code: 'validation_error', message: validationError.trim(), node_id: null }];
  }
  if (validationError instanceof Error && validationError.message.trim()) {
    return [{ code: 'validation_error', message: validationError.message.trim(), node_id: null }];
  }
  return [];
}
