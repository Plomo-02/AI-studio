"""Proposed tool contracts for documentation; these are not callable application tools."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
EXACT={
 'read_project_brief':('project_id, brief_version','Richiesta originale, requisiti con origine, preferenze, policy, budget residuo e stato delle issue.','lettura locale'),
 'describe_domain_schema':('schema_id, schema_hash opzionale, component_type','Schema completo con riferimenti, default, range, condizioni di efficacia e validatori incrociati.','lettura locale'),
 'inspect_component':('component_id, artifact_version','Configurazione dichiarata/effettiva, override, collegamenti e parametri attivi/inattivi.','lettura locale'),
 'list_compatible_resources':('resource_kind, index_id, configuration_hash, scope','Risorse pubbliche disponibili e compatibilità; prontezza distinta da semplice esistenza.','lettura locale'),
 'read_source_evidence':('source_ref, range o region, max_bytes','Estratto/elemento/immagine/tabelle con versione, intervallo e copertura. Nessun path arbitrario.','lettura locale'),
 'request_specialist':('target_role, question, issue_id, artifact_refs, reason, expected_decision','Richiesta con stato, destinatario proprietario, dipendenze e limite di consultazione.','scrive richiesta nel piano'),
 'submit_domain_spec':('component_id, expected_version, schema_id/hash, configuration, rationale, source_refs, test_plan','Specifica immutabile/versionata, campi validati e percorso di ogni violazione. Rifiuta modifiche di un altro dominio o ai segreti.','scrive proposta; non attiva risorse'),
 'validate_domain_spec':('domain_spec_ref, validation_scope','Esiti separati per tipi/range/efficacia, vincoli, compatibilità e prerequisiti. Nessun parere LLM.','controllo locale'),
 'inspect_task_and_corpus':('selected_index_ids, metadata_budget','Fatti del corpus e copertura; non una classificazione semantica finta.','lettura locale'),
 'collect_domain_answers':('consultation_ids, brief_version','Risposte, riferimenti alla domanda, risoluzioni e disaccordi, senza ragionamenti privati.','lettura locale'),
 'inspect_workflow_budget':('job_id','Massimi autorizzati, prenotazioni, uso consuntivo e costi sconosciuti, senza azzerare contatori.','lettura locale'),
 'plan_consultations':('required_decisions, existing_issue_refs, maximum_rounds','Grafo di incarichi pertinenti e deduplicati, dipendenze e stima di chiamate.','piano locale'),
 'inspect_issue_state':('issue_ids, artifact_version','Pubblicazione/consegna/risposta/risoluzione/contestazione e versione dei destinatari.','lettura locale'),
 'describe_parsing_capabilities':('format, mode','Campi efficaci per PDF/Markdown e ramo locale/remoto; limiti e rappresentazioni disponibili.','lettura locale'),
 'inspect_original_regions':('document_ids, pages_or_regions, limit','Originale e parsing affiancati con provenienza. Nessuna lettura di altri file.','lettura locale'),
 'plan_parse':('ParseConfig, document_ids, max_calls/max_tokens','Piano di pagine/immagini, eventuali inferenze e stima prudenziale entro policy.','piano locale'),
 'pilot_parse':('ParseConfig, frozen_document_sample, approved_budget_ref','Elementi effettivi, provenienza, coverage, errori, input/output e consumi; accuracy solo con riferimenti.','può chiamare modelli; sandbox'),
 'compare_parsed_evidence':('parse_artifact_refs, reference_annotations opzionali','Differenze strutturali/provenienza; metriche annotate soltanto se il riferimento esiste.','confronto locale'),
 'describe_chunking_effects':('ChunkConfig, tokenizer_ref','Parametri attivi, normalizzazioni, limiti e compatibilità tokenizer.','lettura locale'),
 'preview_chunking_set':('ChunkConfig, representative_document_ids, approved_budget_ref se semantic','Anteprime multiple con offset, parent/window, distribuzioni e campionamento esplicito.','locale; embedding solo con budget'),
 'inspect_chunk_distribution':('index_or_preview_ref','Percentili token, lunghezze, duplicazioni/overlap, confini e rapporto child/parent con copertura.','lettura locale'),
 'compare_chunking_retrieval':('candidate_index_specs, fixed_dev_ids, retrieval_control, approved_budget_ref','Copertura e retrieval su input uguali; costi/risorse separate dalla qualità dei confini.','prova limitata; inferenze possibili'),
 'plan_index_version':('source_index_id, ChunkConfig, ParseConfig opzionale','Nuova versione prevista, eredità degli originali, compatibilità gold e piano di risorse.','piano locale'),
 'list_model_capabilities':('task, modalities, allowed_execution_targets','Catalogo con origine/data, limiti noti e adattatori; non inventa specifiche o prezzi.','catalogo locale o rete autorizzata; nessuna inferenza'),
 'inspect_runtime_capabilities':('runtime_id autorizzato','Backend e hardware noti, modalità, memoria e adapter disponibili/mancanti. Nessuna shell o scansione arbitraria.','lettura di capacità autorizzate'),
 'inspect_vector_compatibility':('index_or_knowledge_id, EmbeddingConfig','Spazio/dimensioni/template/revisione/modalità confrontati; readiness per chunk/nodi/comunità.','lettura locale'),
 'plan_embedding':('EmbeddingConfig, document_or_graph_scope','Batch, byte/immagini, compatibilità e massimo di richieste/costo; nessuna preparazione implicita.','piano locale'),
 'pilot_embedding_comparison':('candidate_embedding_specs, fixed_sample, retrieval_control, approved_budget_ref','Vettori campione isolati, recupero, costi e compatibilità; non riusa cache errate.','inferenze limitate; sandbox'),
 'propose_runtime_target':('task, model_ref/revision, backend, hardware_requirements, capability_evidence','Specifica proposta di esecuzione locale/cloud con stato supported/requires_adapter/unknown e prerequisiti.','scrive proposta'),
 'describe_retrieval_capabilities':('retrieval_type, index_id','Algoritmi e filtri effettivamente supportati, score, vettori e vincoli.','lettura locale'),
 'retrieval_probe':('RetrievalConfig, query_or_dev_id, index_id, approved_budget_ref se necessario','Ranking/fonti, contesto richiesto, metriche e costi; scope preciso. Estensione proposta dell’attuale probe.','BM25 locale; densa/ibrida può usare embedding'),
 'compare_retrieval_candidates':('full_candidate_specs, strong_bm25_control, fixed_dev_ids, approved_budget_ref','Confronto a parità di dati/budget con errori nel denominatore e opzione mantieni baseline.','prova limitata'),
 'inspect_filter_keys':('index_id, field_names opzionali','Metadati effettivamente presenti, tipi/valori campionati e operatori ammessi.','lettura locale'),
 'inspect_ranked_evidence':('run_or_probe_ref, limit','Query effettiva, ranking, fusioni/score, sorgenti e parametri consumati.','lettura locale'),
 'describe_knowledge_schemas':('BuildConfig|GraphRetrievalConfig|GraphAgentConfig, component_type','Schema completo e semantica per modalità, campi bloccati/dinamici e limiti incrociati.','lettura locale'),
 'inspect_knowledge_evidence':('graph_id, nodes/relations/community_refs, limit','Nodi, relazioni, comunità e supporto canonico con copertura; non soli conteggi.','lettura locale'),
 'inspect_knowledge_vectors':('graph_id, EmbeddingConfig','Readiness separata di entità/comunità/chunk e compatibilità delle versioni.','lettura locale'),
 'plan_knowledge_build':('BuildConfig, source_index_id, authorized_caps','Piano di costruzione/sintesi, risorse e massimo di chiamate/token/tempo.','piano locale'),
 'pilot_knowledge_extraction':('BuildConfig, frozen_chunk_sample, approved_budget_ref','Estrazione reale limitata con provenienza, qualità solo se annotata, parametri applicati e cap del pilot visibili.','può chiamare modelli; sandbox'),
 'graph_retrieval_probe':('GraphRetrievalConfig, query_or_dev_id, graph_id, approved_budget_ref','Seed, sottografo/traversata/percorso, selezione comunità/chunk, fusione, fonti e score.','locale o embedding sotto budget'),
 'graph_agent_plan_probe':('GraphAgentConfig, GraphRetrievalConfig, query, approved_budget_ref','Catalogo effettivo, decisione singola, parametri bloccati/clampati e fallback distinto dal piano valido.','al massimo le inferenze pianificate'),
 'compare_graph_and_bm25':('graph_candidate_specs, strong_bm25_control, fixed_dev_ids, approved_budget_ref','Metriche/costo/latenza e condizioni di pareggio o vantaggio; nessuna scelta da utility_probability.','prova limitata'),
 'inspect_rag_alignment':('classic_report_ref, graph_report_ref, chunking_ref','Hash profilo/chunking/risorse/domande e differenze che impediscono il confronto.','controllo locale'),
 'read_comparison_results':('experiment_refs, candidate_versions','Misure pertinenti al candidato esatto, limiti e fallimenti; non verdetti di altri modelli.','lettura locale'),
 'request_targeted_rag_test':('hypothesis, candidate_refs, required_metric, approved_budget_ref','Richiesta di prova a evaluation con scope congelato e costo pianificato.','richiesta, non esecuzione libera'),
 'preview_query_transforms':('RewriteConfig/MultiQueryConfig/HyDEConfig, query, allowed_memory_ref, approved_budget_ref','Originale/risolta/varianti/embedding_text separati con ambiguità, riferimenti e consumi.','può chiamare modelli'),
 'inspect_query_lineage':('run_or_preview_ref','Origine, antecedenti, trasformazioni e domanda passata a ciascun componente.','lettura locale'),
 'compare_query_retrieval':('transform_specs, retrieval_control, fixed_dev_cases, approved_budget_ref','Confronto con query originale, beneficio, errori e costi a parità di risorse.','prova limitata'),
 'inspect_rewrite_ambiguity':('rewrite_artifact_ref, declared_antecedents','Contratto, riferimenti e on_error/on_ambiguity effettivi; non risolve fatti senza prove.','controllo locale'),
 'inspect_context_assembly':('evidence_refs, index_id, context_tokens','Evidenze inviate/scartate, etichette, espansioni, fallback e budget effettivo.','locale'),
 'postprocess_probe':('MMRConfig/RerankConfig/MergeConfig, fixed_evidence_refs, query_ref, approved_budget_ref','Risultati del singolo passaggio, score, vettori usati e costi.','MMR/merge locale; rerank sotto budget'),
 'compare_postprocess_order':('two_valid_stage_orders, fixed_evidence_refs, query_ref, approved_budget_ref','Copertura/score e costo delle due composizioni senza cambiare input.','prova limitata'),
 'inspect_evidence_merge':('evidence_a_ref, evidence_b_ref, MergeConfig','Risultati deduplicati/limitati e provenienza preservata.','locale'),
 'estimate_context_budget':('evidence_refs, memory_ref opzionale, tokenizer_ref','Budget E5, memoria separata e overhead; non token fatturati inventati.','locale'),
 'inspect_architecture_capabilities':('required_behaviors','Nodi/porte, tipi di agente/loop/router e adapter supportati o mancanti.','lettura locale'),
 'plan_pipeline_dependencies':('pipeline_design_ref, domain_spec_refs','Dipendenze, cicli interni consentiti e componenti senza specifica.','controllo locale'),
 'inspect_execution_cost_bounds':('flowgraph_or_architecture_ref, runtime_caps','Massimo di passi/tool/modelli lungo rami e loop, limiti globali e prerequisiti.','piano locale'),
 'compare_architecture_plans':('simple_plan_ref, candidate_refs, acceptance_criteria','Differenze di complessità, risorse, stime e prove richieste; non punteggio di qualità simulato.','locale'),
 'inspect_generation_contracts':('node_type, model_ref','Campi ammessi, prompt fisso o personalizzabile, schema finale/citazioni/astensione e override.','lettura locale'),
 'preview_effective_prompt':('component_spec, source_refs, memory_ref opzionale','Istruzioni e dati effettivi con separazione e mascheramento; nessuna inferenza.','locale'),
 'validate_answer_contract':('public_answer_artifact, available_source_labels, calculator_observation opzionale','Validità JSON, citazioni e corrispondenza calcolo; supporto semantico separato.','controllo locale'),
 'plan_prompt_comparison':('prompt_specs, fixed_dev_cases, model_refs, approved_budget_ref','Piano di confronto con casi positivi/negativi e costi prima dell’invio.','piano locale'),
 'inspect_public_tool_schemas':('tool_or_connection_refs','Input_schema effettivo, annotazioni read/write, limiti e nomi senza credenziali.','lettura locale; discovery esterna solo autorizzata'),
 'inspect_connection_capabilities':('existing_connection_id, discovery_policy_ref','Stato pubblico auth/protocollo/capacità; nessun token o grant automatico.','può contattare servizio autorizzato per metadati'),
 'inspect_decision_connections':('connection_ids opzionali','Jev/Laya disponibili, backend e URL pubblici, task e stato auth.','lettura locale'),
 'validate_tool_arguments':('tool_schema_ref, arguments','Errori con percorso, cap input e conformità allo schema reale; non invoca il tool.','controllo locale'),
 'plan_tool_test':('existing_tool_ref, arguments, effects_scope, approved_budget_ref','Effetti, rete e massimi; esecuzione operativa richiede scope esplicito.','piano locale'),
 'sandbox_builtin_tool_test':('builtin_name, synthetic_or_selected_corpus_arguments','Risultato e audit di search/read_document/calculator in sandbox; niente endpoint esterno.','locale'),
 'inspect_memory_scope':('conversation_or_node_refs','Politica effettiva, isolamento, priorità nodo/sessione e revisioni.','lettura locale limitata'),
 'preview_memory_selection':('MemoryConfig, authorized_turn_refs, query, approved_budget_ref','Voci selezionate/escluse, riassunti/provenienza, token/byte e consumi.','locale o inferenze sotto budget'),
 'plan_memory_trial':('MemoryConfig, frozen_conversation_cases, approved_budget_ref','Piano multi-turno con ambiguità/isolamento/budget e riferimenti.','piano locale'),
 'run_bounded_conversation_trial':('pipeline_ref, frozen_dev_conversations, approved_budget_ref','Risposte reali turno per turno, fonti/calcoli, stato sessioni e fallimenti.','inferenze sotto budget; sandbox'),
 'inspect_summary_provenance':('memory_artifact_refs','Turni sorgente, revisioni/cache e perdita/copertura rispetto ai riferimenti disponibili.','lettura locale'),
 'inspect_dataset_coverage':('dataset_id, selected_index_id','Compatibilità, categorie, rispondibilità, annotazioni dev e soli metadati di test.','lettura locale; holdout nascosto'),
 'validate_evidence_annotations':('dataset_version, index_id, split=dev','Intervalli canonici e gruppi di evidenza validi; nessuna annotazione inventata.','controllo locale'),
 'plan_experiment_axes':('Axis/SearchRequest, candidate_manifest','Assi validi, prodotto cartesiano, duplicati, budget/run e baseline inclusa.','piano locale'),
 'plan_trial_budget':('trial_plan, approved_limits, price_evidence','Prenotazioni preventive, uso consuntivo e costi sconosciuti distinti. Non aumenta limiti.','piano locale'),
 'run_bounded_dev_comparison':('SearchRequest, frozen_manifest, approved_budget_ref','Run/metriche, costi, denominatori e fallimenti di baseline e candidati; nessun holdout nel feedback.','prove sotto budget'),
 'summarize_pareto_results':('experiment_refs, immutable_user_targets','Esiti ammissibili, compromessi e opzione mantieni baseline, senza modificare gli obiettivi.','locale'),
 'compile_domain_specs':('pipeline_design_ref, immutable_domain_specs, catalog_hash','Flowgraph completo e rapporto campo-per-campo; niente completamenti creativi.','compilazione locale'),
 'validate_flowgraph_contracts':('graph, referenced_resource_specs','Porte, nodi, result_node, parametri e capacità mancanti con percorsi esatti.','controllo locale'),
 'resolve_resource_plan':('candidate_resource_refs, selected_index_id','Binding deterministici a risorse compatibili esistenti o nuove dichiarate, senza preparazione implicita.','piano locale'),
 'inspect_resource_readiness':('resolved_flowgraph, resource_manifest','Structural/resources_ready/can_run distinti, con nodo e prerequisito mancanti.','controllo locale'),
 'compare_compiled_specs':('domain_specs, compiled_graph','Differenze per campo, default applicati e trasformazioni; incompatibilità al proprietario.','controllo locale'),
 'plan_functional_probe':('validated_candidate, approved_budget_ref','Prova minima e limiti; generate=false non promette zero altre inferenze.','piano locale'),
 'check_requirement_coverage':('brief_ref, pipeline_design_ref, domain_specs','Requisiti con origine e componenti che li coprono, lacune e incertezze distinte.','controllo di riferimenti locale'),
 'inspect_contract_evidence':('component_type, schema_id, field_path, alleged_violation','Contratto e condizioni effettive per verificare un’obiezione strutturale.','lettura locale'),
 'inspect_evaluation_claims':('claim_refs, candidate_ids, trial_refs','Quali misure sostengono la frase e quali risultano assenti; nessuna validazione semantica finta.','lettura locale'),
 'submit_scoped_review_issue':('issue_id, component/version, owner_role, requirement/evidence, problem, expected_resolution','Issue consegnata a progettista e specialista, con stato/versione e limite revisioni.','scrive issue nel piano'),
 'verify_manifest_alignment':('candidate_ref, source/config/model/dataset_manifests','Versioni e hash coerenti o divergenze esatte.','controllo locale'),
 'verify_execution_readiness':('candidate_ref, selected_resources, applicable_phase','Prontezza ed eseguibilità rispetto alla fase, senza confondere nuova risorsa dichiarata con mancanza teorica.','controllo locale'),
 'verify_trial_provenance':('trial_refs, candidate_hash, expected_split','Misure riferite al candidato corretto, nessuna selezione sul test o esclusione silenziosa di fallimenti.','controllo locale'),
 'verify_policy_compliance':('candidate_specs, immutable_policy_ref','Vincoli verificabili e condizioni non dimostrate; nessun verdetto altrui come prova.','controllo locale'),
}


def main():
 cards=json.loads((ROOT/'piano-agenti.json').read_text())
 names=sorted({t for c in cards for t in c['proposed_common_tools']+c['proposed_domain_tools']})
 assert set(names)==set(EXACT),(set(names)-set(EXACT),set(EXACT)-set(names))
 data=[];lines=['# Tool proposti per gli specialisti','', 'Questi contratti sono un piano. Nessun tool nuovo è stato implementato o eseguito. I parametri di configurazione indicano gli schemi completi censiti, non una loro sotto-selezione arbitraria.','',
 'Tutti gli strumenti hanno scope di account/progetto/corpus, artefatti versionati e limiti di output. Le inferenze richiedono un budget già autorizzato e condiviso; i test operativi esterni richiedono uno scope distinto dal semplice elenco delle capacità.','']
 for name in names:
  inputs,output,effect=EXACT[name]
  roles=[c['id']for c in cards if name in c['proposed_common_tools']+c['proposed_domain_tools']]
  data.append({'name':name,'status':'proposed_not_implemented','roles':roles,'inputs':inputs,'returns':output,'effects':effect,
    'errors':['scope_or_owner_violation','schema_or_effective_parameter_violation','resource_or_version_mismatch','budget_or_authorization_missing'],
    'notes':'Common-tool availability is scoped per role and phase, not unrestricted access to all domains.'})
  lines += [f'## `{name}`','',f"**Ruoli:** {', '.join(roles)}.",'',f'**Input:** {inputs}.','',f'**Restituisce:** {output}','',f'**Effetti:** {effect}.','']
 (ROOT/'tool-proposti.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
 (ROOT/'TOOL_PROPOSTI.md').write_text('\n'.join(lines)+'\n')
 print(json.dumps({'proposed_tool_contracts':len(data),'implemented_tools_added':0,'model_calls':0}))


if __name__=='__main__':main()
