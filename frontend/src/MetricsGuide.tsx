import { type Locale, useUIPreferences } from './uiPreferences';

export function getObjectives(locale: Locale = 'en'): Record<string, string> {
  return locale === 'it'
    ? {
        evidence_recall_at_5: 'Evidence Recall@5',
        ndcg_at_k: 'nDCG@k',
        mrr_at_k: 'MRR@k',
        precision_at_k: 'Precision@k',
        context_evidence_recall: 'Evidenze nel contesto',
        faithfulness: 'Faithfulness · giudice LLM',
        answer_relevance: 'Pertinenza · giudice LLM',
        answer_correctness: 'Correttezza · giudice LLM',
      }
    : {
        evidence_recall_at_5: 'Evidence Recall@5',
        ndcg_at_k: 'nDCG@k',
        mrr_at_k: 'MRR@k',
        precision_at_k: 'Precision@k',
        context_evidence_recall: 'Evidence in context',
        faithfulness: 'Faithfulness · LLM judge',
        answer_relevance: 'Answer relevance · LLM judge',
        answer_correctness: 'Correctness · LLM judge',
      };
}

export const objectives: Record<string, string> = getObjectives('en');

export function MetricsGuide() {
  const { tr } = useUIPreferences();
  return <details className="metrics-guide"><summary>{tr('Metriche disponibili in AI Studio', 'Available metrics in AI Studio')}</summary><table><thead><tr><th>{tr('Area', 'Area')}</th><th>{tr('Metriche', 'Metrics')}</th><th>{tr('Cosa serve', 'Requirements')}</th></tr></thead><tbody>
    <tr><td>{tr('Recupero', 'Retrieval')}</td><td>{tr('Evidence Recall@5, insieme completo di evidenze, Precision@k, MRR@k, nDCG@k', 'Evidence Recall@5, full evidence set, Precision@k, MRR@k, nDCG@k')}</td><td>{tr('Domande rispondibili con passaggi fonte annotati. Recall@5 conta un’evidenza coperta almeno all’80%.', 'Answerable questions with annotated source passages. Recall@5 counts evidence covered at least 80%.')}</td></tr>
    <tr><td>{tr('Contesto e citazioni', 'Context & citations')}</td><td>{tr('Copertura delle evidenze nel contesto, validità dei riferimenti citati, numero di citazioni, chunk e token del contesto', 'Context evidence coverage, cited reference validity, citation count, context chunks and tokens')}</td><td>{tr('La copertura richiede annotazioni. La validità delle citazioni controlla i riferimenti; non dimostra il supporto delle affermazioni.', 'Coverage requires annotations. Citation validity checks references; it does not prove claim support.')}</td></tr>
    <tr><td>{tr('Risposta', 'Answer')}</td><td>{tr('Faithfulness, pertinenza e correttezza · rubriche 0 / 0,5 / 1', 'Faithfulness, relevance, and correctness · 0 / 0.5 / 1 rubrics')}</td><td>{tr('Valutazione di un modello, con una chiamata aggiuntiva. La correttezza richiede una risposta di riferimento. Le stime vanno distinte dalle misure sulle fonti.', 'Model-based evaluation with an extra call. Correctness requires a reference answer. Judge estimates differ from source metrics.')}</td></tr>
    <tr><td>{tr('Tempi e volumi', 'Latency & volumes')}</td><td>{tr('Tempo totale e dei nodi, retrieval, contesto, generazione, preparazione query, post processing, chunk e documenti recuperati', 'Total and per-node duration, retrieval, context, generation, query prep, post-processing, retrieved chunks and documents')}</td><td>{tr('Trace della run. I dettagli dei singoli passaggi si aprono dal Flowgraph.', 'Run trace. Per-step details open from the Flowgraph.')}</td></tr>
    <tr><td>{tr('Consumi', 'Usage')}</td><td>{tr('Richieste API, token input/output/reasoning se riportati, token API complessivi, costo query, generazione, embedding e trasformazioni', 'API requests, input/output/reasoning tokens when reported, total API tokens, query, generation, embedding, and transform cost')}</td><td>{tr('Il servizio deve restituire i consumi. Un valore assente rimane non disponibile.', 'Provider must report usage. Missing values remain unavailable.')}</td></tr>
    <tr><td>{tr('Diagnostica', 'Diagnostics')}</td><td>{tr('Cache embedding, modello usato, astensione, rami eseguiti o saltati, chiamate tool, iterazioni e motivo di arresto', 'Embedding cache, model used, abstention, executed or skipped branches, tool calls, iterations, and stop reason')}</td><td>{tr('Risultati, trace e log della run.', 'Run results, trace, and logs.')}</td></tr>
  </tbody></table></details>;
}
