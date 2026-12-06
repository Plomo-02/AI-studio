import { describe, expect, it } from 'vitest';
import {
  type AutoTuneSuggestion,
  describeNoWinnerBanner,
  estimateDurationLabel,
  estimateVariantCount,
  resolveApplyOutcome,
  suggestionToAxes,
  toggleAxisChipValue,
} from '../experimentHelpers';
import type { Graph } from '../graphTypes';

const SAMPLE_SUGGESTION: AutoTuneSuggestion = {
  preset: 'balanced',
  is_pure_bm25: true,
  dense_ready: false,
  compatible_indexes: [],
  axes: [
    {
      node_id: 'retrieve',
      field: 'top_k',
      label: 'Retrieval top-k',
      values: [3, 5],
      options: [2, 3, 5, 8],
    },
    {
      node_id: 'rerank',
      field: 'top_k',
      label: 'Rerank top-k',
      values: [3, 5],
      options: [2, 3, 5],
    },
  ],
  structural_toggles: [{ node_id: 'rerank', node_type: 'rerank', values: [true, false] }],
  limits: {
    max_variants: 36,
    stage2_top_k: 5,
    exhaustive: false,
    validate_test: true,
  },
  estimated_variants: 7,
};

describe('Auto-Tune guided helpers', () => {
  it('converts suggestions to axes and estimates variants skipping child axes when OFF', () => {
    const axes = suggestionToAxes(SAMPLE_SUGGESTION);
    expect(axes).toHaveLength(2);
    // rerank=True -> 2 * 2 = 4; rerank=False -> 2 * 1 = 2; total + baseline = 7
    expect(estimateVariantCount(axes, SAMPLE_SUGGESTION.structural_toggles)).toBe(7);
  });

  it('toggles chip values without allowing empty axes', () => {
    const initial = suggestionToAxes(SAMPLE_SUGGESTION);
    const added = toggleAxisChipValue(initial, 'retrieve', 'top_k', 8);
    expect(added[0].values).toEqual([3, 5, 8]);

    const removed = toggleAxisChipValue(added, 'retrieve', 'top_k', 5);
    expect(removed[0].values).toEqual([3, 8]);

    const oneLeft = toggleAxisChipValue(removed, 'retrieve', 'top_k', 3);
    expect(oneLeft[0].values).toEqual([8]);

    // Never leaves an axis empty
    const stillOne = toggleAxisChipValue(oneLeft, 'retrieve', 'top_k', 8);
    expect(stillOne[0].values).toEqual([8]);
  });

  it('estimates duration accounting for cache hits and objective kind', () => {
    expect(estimateDurationLabel(10, 10, false, 'it')).toBe('< 1s (in cache)');
    expect(estimateDurationLabel(10, 0, false, 'en')).toBe('~4s');
    expect(estimateDurationLabel(20, 0, true, 'it')).toBe('~1 min');
  });

  it('requires confirmation on canvas drift and returns no-winner banner when best is null', () => {
    const graph: Graph = { schema_version: 1, kind: 'query', nodes: [], edges: [], layout: {} };
    const drifted = resolveApplyOutcome({
      variant_id: 'v2',
      label: 'Variant 2',
      mode: 'single_graph',
      drifted: true,
      graph,
    });
    expect(drifted.kind).toBe('confirm_drift');

    const clean = resolveApplyOutcome({
      variant_id: 'v2',
      label: 'Variant 2',
      mode: 'single_graph',
      drifted: false,
      graph,
    });
    expect(clean).toEqual({ kind: 'apply', graph });

    const banner = describeNoWinnerBanner(
      {
        status: 'completed',
        best: null,
        no_winner_reason: 'Nessuna configurazione rispetta tutti i vincoli impostati.',
        constraint_summary: { excluded_by: { max_mean_ms: 2, max_cost_usd: 0, max_error_rate: 1 } },
      },
      'it',
    );
    expect(banner?.title).toBe('Nessun vincitore automatico');
    expect(banner?.body).toContain('max_mean_ms: 2');
    expect(banner?.body).toContain('max_error_rate: 1');

    expect(
      describeNoWinnerBanner({
        status: 'completed',
        best: { variant_id: 'v1' },
        no_winner_reason: 'ignored',
      }),
    ).toBeNull();
  });
});
