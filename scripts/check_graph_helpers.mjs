// Verifica delle modifiche strutturali del canvas; Node 24 esegue direttamente i tipi rimovibili.
import assert from 'node:assert/strict';
import { insertOptional, normalizeGraph, swapPostprocessors } from '../frontend/src/graphTypes.ts';

const n = (id, type = id) => ({ id, type, parameters: {} });
const e = (source, source_port, target, target_port) => ({ source, source_port, target, target_port });
const baseline = { schema_version: 1, kind: 'query', result_node: 'generate', layout: {}, nodes: [n('query'), n('index', 'index_ref'), n('retrieve'), n('context'), n('generate')], edges: [e('query', 'query', 'retrieve', 'query'), e('index', 'index', 'retrieve', 'index'), e('retrieve', 'evidence', 'context', 'evidence'), e('context', 'context', 'generate', 'context'), e('query', 'query', 'generate', 'query')] };
const rewrite = insertOptional(baseline, 'rewrite', { defaults: {} });
assert(rewrite.edges.some(x => x.source === 'rewrite' && x.target === 'generate'));
assert(rewrite.edges.some(x => x.source === 'rewrite' && x.target === 'retrieve'));
assert(rewrite.edges.some(x => x.source === 'query' && x.target === 'rewrite'));
const ranked = insertOptional(rewrite, 'rerank', { defaults: {} });
assert(ranked.edges.some(x => x.source === 'rewrite' && x.target === 'rerank' && x.target_port === 'query'));
const withMMR = insertOptional(ranked, 'mmr', { defaults: {} });
assert(!withMMR.edges.some(x => x.target === 'mmr' && x.target_port === 'query'));
const extra = [e('query', 'query', 'other_search', 'query'), e('index', 'index', 'other_search', 'index'), e('other_search', 'evidence', 'other_context', 'evidence')];
const branched = { ...withMMR, nodes: [...withMMR.nodes, n('other_search', 'retrieve'), n('other_context', 'context')], edges: [...withMMR.edges, ...extra] };
const snapshot = JSON.stringify(branched);
const swapped = swapPostprocessors(branched, 'mmr');
assert(swapped.edges.some(x => x.source === 'mmr' && x.target === 'rerank'));
assert(swapped.edges.some(x => x.source === 'rerank' && x.target === 'context'));
for (const edge of extra) assert(swapped.edges.some(x => JSON.stringify(x) === JSON.stringify(edge)));
assert.equal(JSON.stringify(branched), snapshot);
const fanout = { ...branched, edges: [...branched.edges, e('rerank', 'evidence', 'other_context', 'evidence')] };
assert.equal(swapPostprocessors(fanout, 'rerank'), fanout);
assert.deepEqual(normalizeGraph({ ...withMMR, edges: [...withMMR.edges, e('query', 'query', 'mmr', 'query')] }), withMMR);
console.log('Graph helpers: rewrite esplicito, MMR, swap locale e migrazione verificati.');
