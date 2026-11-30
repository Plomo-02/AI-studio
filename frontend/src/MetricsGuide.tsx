export const objectives: Record<string, string> = { evidence_recall_at_5: 'Evidence Recall@5', ndcg_at_k: 'nDCG@k', mrr_at_k: 'MRR@k', precision_at_k: 'Precision@k', context_evidence_recall: 'Evidenze nel contesto', faithfulness: 'Faithfulness · giudice LLM', answer_relevance: 'Pertinenza · giudice LLM', answer_correctness: 'Correttezza · giudice LLM' };
export function MetricsGuide() {
  return <details className="metrics-guide"><summary>Metriche disponibili in AI Studio</summary><table><thead><tr><th>Area</th><th>Metriche</th><th>Cosa serve</th></tr></thead><tbody>
    <tr><td>Recupero</td><td>Evidence Recall@5, insieme completo di evidenze, Precision@k, MRR@k, nDCG@k</td><td>Domande rispondibili con passaggi fonte annotati. Recall@5 conta un’evidenza coperta almeno all’80%.</td></tr>
    <tr><td>Contesto e citazioni</td><td>Copertura delle evidenze nel contesto, validità dei riferimenti citati, numero di citazioni, chunk e token del contesto</td><td>La copertura richiede annotazioni. La validità delle citazioni controlla i riferimenti; non dimostra il supporto delle affermazioni.</td></tr>
    <tr><td>Risposta</td><td>Faithfulness, pertinenza e correttezza · rubriche 0 / 0,5 / 1</td><td>Valutazione di un modello, con una chiamata aggiuntiva. La correttezza richiede una risposta di riferimento. Le stime vanno distinte dalle misure sulle fonti.</td></tr>
    <tr><td>Tempi e volumi</td><td>Tempo totale e dei nodi, retrieval, contesto, generazione, preparazione query, post processing, chunk e documenti recuperati</td><td>Trace della run. I dettagli dei singoli passaggi si aprono dal Flowgraph.</td></tr>
    <tr><td>Consumi</td><td>Richieste API, token input/output/reasoning se riportati, token API complessivi, costo query, generazione, embedding e trasformazioni</td><td>Il servizio deve restituire i consumi. Un valore assente rimane non disponibile.</td></tr>
    <tr><td>Diagnostica</td><td>Cache embedding, modello usato, astensione, rami eseguiti o saltati, chiamate tool, iterazioni e motivo di arresto</td><td>Risultati, trace e log della run.</td></tr>
  </tbody></table></details>;
}
