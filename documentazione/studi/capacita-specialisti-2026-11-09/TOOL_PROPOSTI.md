# Tool proposti per gli specialisti

Questi contratti sono un piano. Nessun tool nuovo è stato implementato o eseguito. I parametri di configurazione indicano gli schemi completi censiti, non una loro sotto-selezione arbitraria.

Tutti gli strumenti hanno scope di account/progetto/corpus, artefatti versionati e limiti di output. Le inferenze richiedono un budget già autorizzato e condiviso; i test operativi esterni richiedono uno scope distinto dal semplice elenco delle capacità.

## `check_requirement_coverage`

**Ruoli:** critic.

**Input:** brief_ref, pipeline_design_ref, domain_specs.

**Restituisce:** Requisiti con origine e componenti che li coprono, lacune e incertezze distinte.

**Effetti:** controllo di riferimenti locale.

## `collect_domain_answers`

**Ruoli:** analyst.

**Input:** consultation_ids, brief_version.

**Restituisce:** Risposte, riferimenti alla domanda, risoluzioni e disaccordi, senza ragionamenti privati.

**Effetti:** lettura locale.

## `compare_architecture_plans`

**Ruoli:** architecture.

**Input:** simple_plan_ref, candidate_refs, acceptance_criteria.

**Restituisce:** Differenze di complessità, risorse, stime e prove richieste; non punteggio di qualità simulato.

**Effetti:** locale.

## `compare_chunking_retrieval`

**Ruoli:** chunking.

**Input:** candidate_index_specs, fixed_dev_ids, retrieval_control, approved_budget_ref.

**Restituisce:** Copertura e retrieval su input uguali; costi/risorse separate dalla qualità dei confini.

**Effetti:** prova limitata; inferenze possibili.

## `compare_compiled_specs`

**Ruoli:** assembler.

**Input:** domain_specs, compiled_graph.

**Restituisce:** Differenze per campo, default applicati e trasformazioni; incompatibilità al proprietario.

**Effetti:** controllo locale.

## `compare_graph_and_bm25`

**Ruoli:** graph_rag.

**Input:** graph_candidate_specs, strong_bm25_control, fixed_dev_ids, approved_budget_ref.

**Restituisce:** Metriche/costo/latenza e condizioni di pareggio o vantaggio; nessuna scelta da utility_probability.

**Effetti:** prova limitata.

## `compare_parsed_evidence`

**Ruoli:** documents.

**Input:** parse_artifact_refs, reference_annotations opzionali.

**Restituisce:** Differenze strutturali/provenienza; metriche annotate soltanto se il riferimento esiste.

**Effetti:** confronto locale.

## `compare_postprocess_order`

**Ruoli:** context.

**Input:** two_valid_stage_orders, fixed_evidence_refs, query_ref, approved_budget_ref.

**Restituisce:** Copertura/score e costo delle due composizioni senza cambiare input.

**Effetti:** prova limitata.

## `compare_query_retrieval`

**Ruoli:** query.

**Input:** transform_specs, retrieval_control, fixed_dev_cases, approved_budget_ref.

**Restituisce:** Confronto con query originale, beneficio, errori e costi a parità di risorse.

**Effetti:** prova limitata.

## `compare_retrieval_candidates`

**Ruoli:** classic_rag.

**Input:** full_candidate_specs, strong_bm25_control, fixed_dev_ids, approved_budget_ref.

**Restituisce:** Confronto a parità di dati/budget con errori nel denominatore e opzione mantieni baseline.

**Effetti:** prova limitata.

## `compile_domain_specs`

**Ruoli:** assembler.

**Input:** pipeline_design_ref, immutable_domain_specs, catalog_hash.

**Restituisce:** Flowgraph completo e rapporto campo-per-campo; niente completamenti creativi.

**Effetti:** compilazione locale.

## `describe_chunking_effects`

**Ruoli:** chunking.

**Input:** ChunkConfig, tokenizer_ref.

**Restituisce:** Parametri attivi, normalizzazioni, limiti e compatibilità tokenizer.

**Effetti:** lettura locale.

## `describe_domain_schema`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** schema_id, schema_hash opzionale, component_type.

**Restituisce:** Schema completo con riferimenti, default, range, condizioni di efficacia e validatori incrociati.

**Effetti:** lettura locale.

## `describe_knowledge_schemas`

**Ruoli:** graph_rag.

**Input:** BuildConfig|GraphRetrievalConfig|GraphAgentConfig, component_type.

**Restituisce:** Schema completo e semantica per modalità, campi bloccati/dinamici e limiti incrociati.

**Effetti:** lettura locale.

## `describe_parsing_capabilities`

**Ruoli:** documents.

**Input:** format, mode.

**Restituisce:** Campi efficaci per PDF/Markdown e ramo locale/remoto; limiti e rappresentazioni disponibili.

**Effetti:** lettura locale.

## `describe_retrieval_capabilities`

**Ruoli:** classic_rag.

**Input:** retrieval_type, index_id.

**Restituisce:** Algoritmi e filtri effettivamente supportati, score, vettori e vincoli.

**Effetti:** lettura locale.

## `estimate_context_budget`

**Ruoli:** context.

**Input:** evidence_refs, memory_ref opzionale, tokenizer_ref.

**Restituisce:** Budget E5, memoria separata e overhead; non token fatturati inventati.

**Effetti:** locale.

## `graph_agent_plan_probe`

**Ruoli:** graph_rag.

**Input:** GraphAgentConfig, GraphRetrievalConfig, query, approved_budget_ref.

**Restituisce:** Catalogo effettivo, decisione singola, parametri bloccati/clampati e fallback distinto dal piano valido.

**Effetti:** al massimo le inferenze pianificate.

## `graph_retrieval_probe`

**Ruoli:** graph_rag.

**Input:** GraphRetrievalConfig, query_or_dev_id, graph_id, approved_budget_ref.

**Restituisce:** Seed, sottografo/traversata/percorso, selezione comunità/chunk, fusione, fonti e score.

**Effetti:** locale o embedding sotto budget.

## `inspect_architecture_capabilities`

**Ruoli:** architecture.

**Input:** required_behaviors.

**Restituisce:** Nodi/porte, tipi di agente/loop/router e adapter supportati o mancanti.

**Effetti:** lettura locale.

## `inspect_chunk_distribution`

**Ruoli:** chunking.

**Input:** index_or_preview_ref.

**Restituisce:** Percentili token, lunghezze, duplicazioni/overlap, confini e rapporto child/parent con copertura.

**Effetti:** lettura locale.

## `inspect_component`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** component_id, artifact_version.

**Restituisce:** Configurazione dichiarata/effettiva, override, collegamenti e parametri attivi/inattivi.

**Effetti:** lettura locale.

## `inspect_connection_capabilities`

**Ruoli:** tools.

**Input:** existing_connection_id, discovery_policy_ref.

**Restituisce:** Stato pubblico auth/protocollo/capacità; nessun token o grant automatico.

**Effetti:** può contattare servizio autorizzato per metadati.

## `inspect_context_assembly`

**Ruoli:** context.

**Input:** evidence_refs, index_id, context_tokens.

**Restituisce:** Evidenze inviate/scartate, etichette, espansioni, fallback e budget effettivo.

**Effetti:** locale.

## `inspect_contract_evidence`

**Ruoli:** critic.

**Input:** component_type, schema_id, field_path, alleged_violation.

**Restituisce:** Contratto e condizioni effettive per verificare un’obiezione strutturale.

**Effetti:** lettura locale.

## `inspect_dataset_coverage`

**Ruoli:** evaluation.

**Input:** dataset_id, selected_index_id.

**Restituisce:** Compatibilità, categorie, rispondibilità, annotazioni dev e soli metadati di test.

**Effetti:** lettura locale; holdout nascosto.

## `inspect_decision_connections`

**Ruoli:** tools.

**Input:** connection_ids opzionali.

**Restituisce:** Jev/Laya disponibili, backend e URL pubblici, task e stato auth.

**Effetti:** lettura locale.

## `inspect_evaluation_claims`

**Ruoli:** critic.

**Input:** claim_refs, candidate_ids, trial_refs.

**Restituisce:** Quali misure sostengono la frase e quali risultano assenti; nessuna validazione semantica finta.

**Effetti:** lettura locale.

## `inspect_evidence_merge`

**Ruoli:** context.

**Input:** evidence_a_ref, evidence_b_ref, MergeConfig.

**Restituisce:** Risultati deduplicati/limitati e provenienza preservata.

**Effetti:** locale.

## `inspect_execution_cost_bounds`

**Ruoli:** architecture.

**Input:** flowgraph_or_architecture_ref, runtime_caps.

**Restituisce:** Massimo di passi/tool/modelli lungo rami e loop, limiti globali e prerequisiti.

**Effetti:** piano locale.

## `inspect_filter_keys`

**Ruoli:** classic_rag.

**Input:** index_id, field_names opzionali.

**Restituisce:** Metadati effettivamente presenti, tipi/valori campionati e operatori ammessi.

**Effetti:** lettura locale.

## `inspect_generation_contracts`

**Ruoli:** prompt.

**Input:** node_type, model_ref.

**Restituisce:** Campi ammessi, prompt fisso o personalizzabile, schema finale/citazioni/astensione e override.

**Effetti:** lettura locale.

## `inspect_issue_state`

**Ruoli:** coordinator.

**Input:** issue_ids, artifact_version.

**Restituisce:** Pubblicazione/consegna/risposta/risoluzione/contestazione e versione dei destinatari.

**Effetti:** lettura locale.

## `inspect_knowledge_evidence`

**Ruoli:** graph_rag.

**Input:** graph_id, nodes/relations/community_refs, limit.

**Restituisce:** Nodi, relazioni, comunità e supporto canonico con copertura; non soli conteggi.

**Effetti:** lettura locale.

## `inspect_knowledge_vectors`

**Ruoli:** graph_rag.

**Input:** graph_id, EmbeddingConfig.

**Restituisce:** Readiness separata di entità/comunità/chunk e compatibilità delle versioni.

**Effetti:** lettura locale.

## `inspect_memory_scope`

**Ruoli:** memory.

**Input:** conversation_or_node_refs.

**Restituisce:** Politica effettiva, isolamento, priorità nodo/sessione e revisioni.

**Effetti:** lettura locale limitata.

## `inspect_original_regions`

**Ruoli:** documents.

**Input:** document_ids, pages_or_regions, limit.

**Restituisce:** Originale e parsing affiancati con provenienza. Nessuna lettura di altri file.

**Effetti:** lettura locale.

## `inspect_public_tool_schemas`

**Ruoli:** tools.

**Input:** tool_or_connection_refs.

**Restituisce:** Input_schema effettivo, annotazioni read/write, limiti e nomi senza credenziali.

**Effetti:** lettura locale; discovery esterna solo autorizzata.

## `inspect_query_lineage`

**Ruoli:** query.

**Input:** run_or_preview_ref.

**Restituisce:** Origine, antecedenti, trasformazioni e domanda passata a ciascun componente.

**Effetti:** lettura locale.

## `inspect_rag_alignment`

**Ruoli:** rag_supervisor.

**Input:** classic_report_ref, graph_report_ref, chunking_ref.

**Restituisce:** Hash profilo/chunking/risorse/domande e differenze che impediscono il confronto.

**Effetti:** controllo locale.

## `inspect_ranked_evidence`

**Ruoli:** classic_rag.

**Input:** run_or_probe_ref, limit.

**Restituisce:** Query effettiva, ranking, fusioni/score, sorgenti e parametri consumati.

**Effetti:** lettura locale.

## `inspect_resource_readiness`

**Ruoli:** assembler.

**Input:** resolved_flowgraph, resource_manifest.

**Restituisce:** Structural/resources_ready/can_run distinti, con nodo e prerequisito mancanti.

**Effetti:** controllo locale.

## `inspect_rewrite_ambiguity`

**Ruoli:** query.

**Input:** rewrite_artifact_ref, declared_antecedents.

**Restituisce:** Contratto, riferimenti e on_error/on_ambiguity effettivi; non risolve fatti senza prove.

**Effetti:** controllo locale.

## `inspect_runtime_capabilities`

**Ruoli:** models.

**Input:** runtime_id autorizzato.

**Restituisce:** Backend e hardware noti, modalità, memoria e adapter disponibili/mancanti. Nessuna shell o scansione arbitraria.

**Effetti:** lettura di capacità autorizzate.

## `inspect_summary_provenance`

**Ruoli:** memory.

**Input:** memory_artifact_refs.

**Restituisce:** Turni sorgente, revisioni/cache e perdita/copertura rispetto ai riferimenti disponibili.

**Effetti:** lettura locale.

## `inspect_task_and_corpus`

**Ruoli:** analyst.

**Input:** selected_index_ids, metadata_budget.

**Restituisce:** Fatti del corpus e copertura; non una classificazione semantica finta.

**Effetti:** lettura locale.

## `inspect_vector_compatibility`

**Ruoli:** models.

**Input:** index_or_knowledge_id, EmbeddingConfig.

**Restituisce:** Spazio/dimensioni/template/revisione/modalità confrontati; readiness per chunk/nodi/comunità.

**Effetti:** lettura locale.

## `inspect_workflow_budget`

**Ruoli:** coordinator.

**Input:** job_id.

**Restituisce:** Massimi autorizzati, prenotazioni, uso consuntivo e costi sconosciuti, senza azzerare contatori.

**Effetti:** lettura locale.

## `list_compatible_resources`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** resource_kind, index_id, configuration_hash, scope.

**Restituisce:** Risorse pubbliche disponibili e compatibilità; prontezza distinta da semplice esistenza.

**Effetti:** lettura locale.

## `list_model_capabilities`

**Ruoli:** models.

**Input:** task, modalities, allowed_execution_targets.

**Restituisce:** Catalogo con origine/data, limiti noti e adattatori; non inventa specifiche o prezzi.

**Effetti:** catalogo locale o rete autorizzata; nessuna inferenza.

## `pilot_embedding_comparison`

**Ruoli:** models.

**Input:** candidate_embedding_specs, fixed_sample, retrieval_control, approved_budget_ref.

**Restituisce:** Vettori campione isolati, recupero, costi e compatibilità; non riusa cache errate.

**Effetti:** inferenze limitate; sandbox.

## `pilot_knowledge_extraction`

**Ruoli:** graph_rag.

**Input:** BuildConfig, frozen_chunk_sample, approved_budget_ref.

**Restituisce:** Estrazione reale limitata con provenienza, qualità solo se annotata, parametri applicati e cap del pilot visibili.

**Effetti:** può chiamare modelli; sandbox.

## `pilot_parse`

**Ruoli:** documents.

**Input:** ParseConfig, frozen_document_sample, approved_budget_ref.

**Restituisce:** Elementi effettivi, provenienza, coverage, errori, input/output e consumi; accuracy solo con riferimenti.

**Effetti:** può chiamare modelli; sandbox.

## `plan_consultations`

**Ruoli:** coordinator.

**Input:** required_decisions, existing_issue_refs, maximum_rounds.

**Restituisce:** Grafo di incarichi pertinenti e deduplicati, dipendenze e stima di chiamate.

**Effetti:** piano locale.

## `plan_embedding`

**Ruoli:** models.

**Input:** EmbeddingConfig, document_or_graph_scope.

**Restituisce:** Batch, byte/immagini, compatibilità e massimo di richieste/costo; nessuna preparazione implicita.

**Effetti:** piano locale.

## `plan_experiment_axes`

**Ruoli:** evaluation.

**Input:** Axis/SearchRequest, candidate_manifest.

**Restituisce:** Assi validi, prodotto cartesiano, duplicati, budget/run e baseline inclusa.

**Effetti:** piano locale.

## `plan_functional_probe`

**Ruoli:** assembler.

**Input:** validated_candidate, approved_budget_ref.

**Restituisce:** Prova minima e limiti; generate=false non promette zero altre inferenze.

**Effetti:** piano locale.

## `plan_index_version`

**Ruoli:** chunking.

**Input:** source_index_id, ChunkConfig, ParseConfig opzionale.

**Restituisce:** Nuova versione prevista, eredità degli originali, compatibilità gold e piano di risorse.

**Effetti:** piano locale.

## `plan_knowledge_build`

**Ruoli:** graph_rag.

**Input:** BuildConfig, source_index_id, authorized_caps.

**Restituisce:** Piano di costruzione/sintesi, risorse e massimo di chiamate/token/tempo.

**Effetti:** piano locale.

## `plan_memory_trial`

**Ruoli:** memory.

**Input:** MemoryConfig, frozen_conversation_cases, approved_budget_ref.

**Restituisce:** Piano multi-turno con ambiguità/isolamento/budget e riferimenti.

**Effetti:** piano locale.

## `plan_parse`

**Ruoli:** documents.

**Input:** ParseConfig, document_ids, max_calls/max_tokens.

**Restituisce:** Piano di pagine/immagini, eventuali inferenze e stima prudenziale entro policy.

**Effetti:** piano locale.

## `plan_pipeline_dependencies`

**Ruoli:** architecture.

**Input:** pipeline_design_ref, domain_spec_refs.

**Restituisce:** Dipendenze, cicli interni consentiti e componenti senza specifica.

**Effetti:** controllo locale.

## `plan_prompt_comparison`

**Ruoli:** prompt.

**Input:** prompt_specs, fixed_dev_cases, model_refs, approved_budget_ref.

**Restituisce:** Piano di confronto con casi positivi/negativi e costi prima dell’invio.

**Effetti:** piano locale.

## `plan_tool_test`

**Ruoli:** tools.

**Input:** existing_tool_ref, arguments, effects_scope, approved_budget_ref.

**Restituisce:** Effetti, rete e massimi; esecuzione operativa richiede scope esplicito.

**Effetti:** piano locale.

## `plan_trial_budget`

**Ruoli:** evaluation.

**Input:** trial_plan, approved_limits, price_evidence.

**Restituisce:** Prenotazioni preventive, uso consuntivo e costi sconosciuti distinti. Non aumenta limiti.

**Effetti:** piano locale.

## `postprocess_probe`

**Ruoli:** context.

**Input:** MMRConfig/RerankConfig/MergeConfig, fixed_evidence_refs, query_ref, approved_budget_ref.

**Restituisce:** Risultati del singolo passaggio, score, vettori usati e costi.

**Effetti:** MMR/merge locale; rerank sotto budget.

## `preview_chunking_set`

**Ruoli:** chunking.

**Input:** ChunkConfig, representative_document_ids, approved_budget_ref se semantic.

**Restituisce:** Anteprime multiple con offset, parent/window, distribuzioni e campionamento esplicito.

**Effetti:** locale; embedding solo con budget.

## `preview_effective_prompt`

**Ruoli:** prompt.

**Input:** component_spec, source_refs, memory_ref opzionale.

**Restituisce:** Istruzioni e dati effettivi con separazione e mascheramento; nessuna inferenza.

**Effetti:** locale.

## `preview_memory_selection`

**Ruoli:** memory.

**Input:** MemoryConfig, authorized_turn_refs, query, approved_budget_ref.

**Restituisce:** Voci selezionate/escluse, riassunti/provenienza, token/byte e consumi.

**Effetti:** locale o inferenze sotto budget.

## `preview_query_transforms`

**Ruoli:** query.

**Input:** RewriteConfig/MultiQueryConfig/HyDEConfig, query, allowed_memory_ref, approved_budget_ref.

**Restituisce:** Originale/risolta/varianti/embedding_text separati con ambiguità, riferimenti e consumi.

**Effetti:** può chiamare modelli.

## `propose_runtime_target`

**Ruoli:** models.

**Input:** task, model_ref/revision, backend, hardware_requirements, capability_evidence.

**Restituisce:** Specifica proposta di esecuzione locale/cloud con stato supported/requires_adapter/unknown e prerequisiti.

**Effetti:** scrive proposta.

## `read_comparison_results`

**Ruoli:** rag_supervisor.

**Input:** experiment_refs, candidate_versions.

**Restituisce:** Misure pertinenti al candidato esatto, limiti e fallimenti; non verdetti di altri modelli.

**Effetti:** lettura locale.

## `read_project_brief`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** project_id, brief_version.

**Restituisce:** Richiesta originale, requisiti con origine, preferenze, policy, budget residuo e stato delle issue.

**Effetti:** lettura locale.

## `read_source_evidence`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** source_ref, range o region, max_bytes.

**Restituisce:** Estratto/elemento/immagine/tabelle con versione, intervallo e copertura. Nessun path arbitrario.

**Effetti:** lettura locale.

## `request_specialist`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** target_role, question, issue_id, artifact_refs, reason, expected_decision.

**Restituisce:** Richiesta con stato, destinatario proprietario, dipendenze e limite di consultazione.

**Effetti:** scrive richiesta nel piano.

## `request_targeted_rag_test`

**Ruoli:** rag_supervisor.

**Input:** hypothesis, candidate_refs, required_metric, approved_budget_ref.

**Restituisce:** Richiesta di prova a evaluation con scope congelato e costo pianificato.

**Effetti:** richiesta, non esecuzione libera.

## `resolve_resource_plan`

**Ruoli:** assembler.

**Input:** candidate_resource_refs, selected_index_id.

**Restituisce:** Binding deterministici a risorse compatibili esistenti o nuove dichiarate, senza preparazione implicita.

**Effetti:** piano locale.

## `retrieval_probe`

**Ruoli:** classic_rag.

**Input:** RetrievalConfig, query_or_dev_id, index_id, approved_budget_ref se necessario.

**Restituisce:** Ranking/fonti, contesto richiesto, metriche e costi; scope preciso. Estensione proposta dell’attuale probe.

**Effetti:** BM25 locale; densa/ibrida può usare embedding.

## `run_bounded_conversation_trial`

**Ruoli:** memory.

**Input:** pipeline_ref, frozen_dev_conversations, approved_budget_ref.

**Restituisce:** Risposte reali turno per turno, fonti/calcoli, stato sessioni e fallimenti.

**Effetti:** inferenze sotto budget; sandbox.

## `run_bounded_dev_comparison`

**Ruoli:** evaluation.

**Input:** SearchRequest, frozen_manifest, approved_budget_ref.

**Restituisce:** Run/metriche, costi, denominatori e fallimenti di baseline e candidati; nessun holdout nel feedback.

**Effetti:** prove sotto budget.

## `sandbox_builtin_tool_test`

**Ruoli:** tools.

**Input:** builtin_name, synthetic_or_selected_corpus_arguments.

**Restituisce:** Risultato e audit di search/read_document/calculator in sandbox; niente endpoint esterno.

**Effetti:** locale.

## `submit_domain_spec`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** component_id, expected_version, schema_id/hash, configuration, rationale, source_refs, test_plan.

**Restituisce:** Specifica immutabile/versionata, campi validati e percorso di ogni violazione. Rifiuta modifiche di un altro dominio o ai segreti.

**Effetti:** scrive proposta; non attiva risorse.

## `submit_scoped_review_issue`

**Ruoli:** critic.

**Input:** issue_id, component/version, owner_role, requirement/evidence, problem, expected_resolution.

**Restituisce:** Issue consegnata a progettista e specialista, con stato/versione e limite revisioni.

**Effetti:** scrive issue nel piano.

## `summarize_pareto_results`

**Ruoli:** evaluation.

**Input:** experiment_refs, immutable_user_targets.

**Restituisce:** Esiti ammissibili, compromessi e opzione mantieni baseline, senza modificare gli obiettivi.

**Effetti:** locale.

## `validate_answer_contract`

**Ruoli:** prompt.

**Input:** public_answer_artifact, available_source_labels, calculator_observation opzionale.

**Restituisce:** Validità JSON, citazioni e corrispondenza calcolo; supporto semantico separato.

**Effetti:** controllo locale.

## `validate_domain_spec`

**Ruoli:** analyst, coordinator, documents, chunking, models, classic_rag, graph_rag, rag_supervisor, query, context, architecture, prompt, tools, memory, evaluation, assembler, critic, verifier.

**Input:** domain_spec_ref, validation_scope.

**Restituisce:** Esiti separati per tipi/range/efficacia, vincoli, compatibilità e prerequisiti. Nessun parere LLM.

**Effetti:** controllo locale.

## `validate_evidence_annotations`

**Ruoli:** evaluation.

**Input:** dataset_version, index_id, split=dev.

**Restituisce:** Intervalli canonici e gruppi di evidenza validi; nessuna annotazione inventata.

**Effetti:** controllo locale.

## `validate_flowgraph_contracts`

**Ruoli:** assembler.

**Input:** graph, referenced_resource_specs.

**Restituisce:** Porte, nodi, result_node, parametri e capacità mancanti con percorsi esatti.

**Effetti:** controllo locale.

## `validate_tool_arguments`

**Ruoli:** tools.

**Input:** tool_schema_ref, arguments.

**Restituisce:** Errori con percorso, cap input e conformità allo schema reale; non invoca il tool.

**Effetti:** controllo locale.

## `verify_execution_readiness`

**Ruoli:** verifier.

**Input:** candidate_ref, selected_resources, applicable_phase.

**Restituisce:** Prontezza ed eseguibilità rispetto alla fase, senza confondere nuova risorsa dichiarata con mancanza teorica.

**Effetti:** controllo locale.

## `verify_manifest_alignment`

**Ruoli:** verifier.

**Input:** candidate_ref, source/config/model/dataset_manifests.

**Restituisce:** Versioni e hash coerenti o divergenze esatte.

**Effetti:** controllo locale.

## `verify_policy_compliance`

**Ruoli:** verifier.

**Input:** candidate_specs, immutable_policy_ref.

**Restituisce:** Vincoli verificabili e condizioni non dimostrate; nessun verdetto altrui come prova.

**Effetti:** controllo locale.

## `verify_trial_provenance`

**Ruoli:** verifier.

**Input:** trial_refs, candidate_hash, expected_split.

**Restituisce:** Misure riferite al candidato corretto, nessuna selezione sul test o esclusione silenziosa di fallimenti.

**Effetti:** controllo locale.

