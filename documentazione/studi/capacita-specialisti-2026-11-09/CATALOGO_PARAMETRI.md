# Catalogo completo dei contratti configurabili

Inventario del 9 novembre 2026. Default e limiti dal codice; nessuna configurazione privata o inferenza.

I contratti includono algoritmi, input, operazioni e campi riservati all’utente. I modelli annidati ricompaiono nei diversi contesti: non contare i percorsi come algoritmi indipendenti. I default factory sono definiti dagli schemi referenziati. Le condizioni runtime sono nel file effetti-per-contesto.json e nello studio.

## raglab.accounts.UserSettings

Responsabile proposto: **models**. Campi diretti: 9. Fonte: `src/raglab/accounts.py:25`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `model` | "qwen/qwen3.7-flash" | {"type":"string"} | {"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$"} | dedicated_or_conditional_ui | models |
| `vision_model` | "google/gemini-2.5-flash-lite" | {"type":"string"} | {"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$"} | dedicated_or_conditional_ui | models |
| `providers` | "" | {"type":"string"} | {"maxLength":500} | dedicated_or_conditional_ui | models |
| `reasoning` | "default" | {"type":"string"} | {"pattern":"^(default\|true\|false)$"} | dedicated_or_conditional_ui | models |
| `timeout` | 120 | {"type":"integer"} | {"maximum":300,"minimum":10} | api_or_graph_json_no_dedicated_control | models |
| `output_tokens` | 1536 | {"type":"integer"} | {"maximum":8192,"minimum":128} | dedicated_or_conditional_ui | models |
| `total_tokens` | 40000 | {"type":"integer"} | {"maximum":500000,"minimum":2000} | dedicated_or_conditional_ui | models |
| `embedding` | factory / schema annidato | {"$ref":"#/$defs/EmbeddingConfig"} | {} | dedicated_or_conditional_ui | models |
| `parsing` | factory / schema annidato | {"$ref":"#/$defs/ParsingDefaults"} | {} | dedicated_or_conditional_ui | documents |

## raglab.advisor.api.BuildRequest

Responsabile proposto: **assembler**. Campi diretti: 2. Fonte: `src/raglab/advisor/api.py:34`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `candidate_id` | obbligatorio | {"type":"string"} | {"pattern":"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$"} | request_or_api; see request map | assembler |
| `prepare_resources` | false | {"type":"boolean"} | {} | request_or_api; see request map | assembler |

## raglab.advisor.api.ResumeRequest

Responsabile proposto: **coordinator**. Campi diretti: 6. Fonte: `src/raglab/advisor/api.py:25`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `answer` | null | {"anyOf":[{"maxLength":10000,"type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | coordinator |
| `retry_uncertain` | false | {"type":"boolean"} | {} | request_or_api; see request map | coordinator |
| `max_api_calls` | null | {"anyOf":[{"maximum":300,"minimum":8,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | coordinator |
| `max_estimated_tokens` | null | {"anyOf":[{"maximum":10000000,"minimum":10000,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | coordinator |
| `max_query_calls` | null | {"anyOf":[{"maximum":30,"minimum":1,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | coordinator |
| `max_query_tokens` | null | {"anyOf":[{"maximum":500000,"minimum":1000,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | coordinator |

## raglab.advisor.models.AdvisorRequest

Responsabile proposto: **coordinator**. Campi diretti: 23. Fonte: `src/raglab/advisor/models.py:61`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | "Progetto suggerito" | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | coordinator |
| `goal` | obbligatorio | {"type":"string"} | {"maxLength":10000,"minLength":10} | dedicated_or_conditional_ui | analyst |
| `mode` | "improve" | {"enum":["improve","create","explain","design"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | dedicated_or_conditional_ui | coordinator |
| `graph` | null | {"anyOf":[{"$ref":"#/$defs/Graph"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | architecture |
| `dataset_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{64}$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | evaluation |
| `constraints` | "" | {"type":"string"} | {"maxLength":5000} | dedicated_or_conditional_ui | analyst |
| `models` | factory / schema annidato | {"additionalProperties":{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},"type":"object"} | {"maxProperties":16} | dedicated_or_conditional_ui | prompt |
| `max_rounds` | 2 | {"type":"integer"} | {"maximum":3,"minimum":1} | dedicated_or_conditional_ui | coordinator |
| `discussion_rounds` | 1 | {"type":"integer"} | {"maximum":2,"minimum":0} | api_or_graph_json_no_dedicated_control | coordinator |
| `max_candidates` | 2 | {"type":"integer"} | {"maximum":3,"minimum":1} | dedicated_or_conditional_ui | coordinator |
| `max_api_calls` | 64 | {"type":"integer"} | {"maximum":300,"minimum":8} | dedicated_or_conditional_ui | coordinator |
| `max_estimated_tokens` | 1500000 | {"type":"integer"} | {"maximum":10000000,"minimum":10000} | dedicated_or_conditional_ui | coordinator |
| `max_tool_calls` | 64 | {"type":"integer"} | {"maximum":300,"minimum":0} | api_or_graph_json_no_dedicated_control | coordinator |
| `evaluate` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | evaluation |
| `prepare_resources` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | coordinator |
| `max_dev_questions` | 10 | {"type":"integer"} | {"maximum":50,"minimum":1} | dedicated_or_conditional_ui | evaluation |
| `objective` | "evidence_recall_at_5" | {"enum":["evidence_recall_at_5","ndcg_at_k","mrr_at_k","precision_at_k","context_evidence_recall","faithfulness","answer_relevance","answer_correctness"],"type":"string"} | {} | dedicated_or_conditional_ui | evaluation |
| `max_query_calls` | 8 | {"type":"integer"} | {"maximum":30,"minimum":1} | dedicated_or_conditional_ui | coordinator |
| `max_query_tokens` | 100000 | {"type":"integer"} | {"maximum":500000,"minimum":1000} | dedicated_or_conditional_ui | coordinator |
| `latency_limit_ms` | null | {"anyOf":[{"exclusiveMinimum":0,"type":"number"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | evaluation |
| `query_cost_limit_usd` | null | {"anyOf":[{"exclusiveMinimum":0,"type":"number"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | evaluation |
| `minimum_improvement` | 0 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | evaluation |

## raglab.agent_models.AgentConfig

Responsabile proposto: **architecture**. Campi diretti: 10. Fonte: `src/raglab/agent_models.py:15`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `prompt` | "Rispondi alla domanda in italiano. Usa gli strumenti collegati quando servono." | {"type":"string"} | {"maxLength":12000} | dedicated_or_conditional_ui | prompt |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | prompt |
| `max_steps` | 3 | {"type":"integer"} | {"maximum":8,"minimum":1} | dedicated_or_conditional_ui | architecture |
| `max_tool_calls` | 3 | {"type":"integer"} | {"maximum":16,"minimum":0} | dedicated_or_conditional_ui | tools |
| `max_output_tokens` | 768 | {"type":"integer"} | {"maximum":2048,"minimum":128} | dedicated_or_conditional_ui | prompt |
| `context_tokens` | 2400 | {"type":"integer"} | {"maximum":8000,"minimum":128} | dedicated_or_conditional_ui | context |
| `top_k` | 5 | {"type":"integer"} | {"maximum":50,"minimum":1} | dedicated_or_conditional_ui | classic_rag |
| `require_sources` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | prompt |
| `citation_policy` | "corpus" | {"enum":["corpus","corpus_or_calculator"],"type":"string"} | {} | dedicated_or_conditional_ui | prompt |
| `memory` | null | {"anyOf":[{"$ref":"#/$defs/MemoryConfig"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | memory |

## raglab.agent_models.ComplexityConfig

Responsabile proposto: **architecture**. Campi diretti: 13. Fonte: `src/raglab/agent_models.py:58`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `prompt` | "Valuta la difficoltà della domanda: semplice se basta una risposta diretta, difficile se richiede più passaggi, analisi o strumenti." | {"type":"string"} | {} | dedicated_or_conditional_ui | prompt |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | prompt |
| `mode` | "llm" | {"enum":["llm","keywords","jev","laya"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `route_a` | "Facile · risposta diretta" | {"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `route_b` | "Difficile · ragionamento e strumenti" | {"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `keywords` | factory / schema annidato | {"items":{"type":"string"},"type":"array"} | {"maxItems":100} | dedicated_or_conditional_ui | architecture |
| `max_output_tokens` | 256 | {"type":"integer"} | {"maximum":1024,"minimum":128} | api_or_graph_json_no_dedicated_control | prompt |
| `connection_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{32}$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | tools |
| `decision_model` | "jev-latest" | {"type":"string"} | {"maxLength":200,"minLength":1} | dedicated_or_conditional_ui | architecture |
| `confidence_threshold` | 0.6 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | architecture |
| `fallback` | "b" | {"enum":["a","b"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `easy_model` | "openai/gpt-4.1-mini" | {"type":"string"} | {"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$"} | dedicated_or_conditional_ui | prompt |
| `hard_model` | "openai/gpt-4.1" | {"type":"string"} | {"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$"} | dedicated_or_conditional_ui | prompt |

## raglab.agent_models.DecisionConfig

Responsabile proposto: **architecture**. Campi diretti: 13. Fonte: `src/raglab/agent_models.py:69`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `prompt` | "Scegli il percorso più adatto alla domanda." | {"type":"string"} | {"maxLength":12000} | dedicated_or_conditional_ui | prompt |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | prompt |
| `mode` | "jev" | {"enum":["jev","laya"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `route_a` | "Ricerca nei documenti" | {"type":"string"} | {"maxLength":200,"minLength":1} | dedicated_or_conditional_ui | architecture |
| `route_b` | "Altra elaborazione" | {"type":"string"} | {"maxLength":200,"minLength":1} | dedicated_or_conditional_ui | architecture |
| `keywords` | factory / schema annidato | {"items":{"type":"string"},"type":"array"} | {"maxItems":100} | dedicated_or_conditional_ui | architecture |
| `max_output_tokens` | 256 | {"type":"integer"} | {"maximum":1024,"minimum":128} | api_or_graph_json_no_dedicated_control | prompt |
| `connection_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{32}$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | tools |
| `decision_model` | "jev-latest" | {"type":"string"} | {"maxLength":200,"minLength":1} | dedicated_or_conditional_ui | architecture |
| `confidence_threshold` | 0.6 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | architecture |
| `fallback` | "b" | {"enum":["a","b"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `question_type` | "choice" | {"enum":["choice","noul","score"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `threshold` | 0.5 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | architecture |

## raglab.agent_models.IndexRefConfig

Responsabile proposto: **chunking**. Campi diretti: 1. Fonte: `src/raglab/agent_models.py:11`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `index_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{64}$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | chunking |

## raglab.agent_models.LoopConfig

Responsabile proposto: **architecture**. Campi diretti: 14. Fonte: `src/raglab/agent_models.py:31`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `prompt` | "Rispondi alla domanda in italiano. Usa gli strumenti collegati quando servono." | {"type":"string"} | {"maxLength":12000} | dedicated_or_conditional_ui | prompt |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | prompt |
| `max_steps` | 3 | {"type":"integer"} | {"maximum":8,"minimum":1} | dedicated_or_conditional_ui | architecture |
| `max_tool_calls` | 3 | {"type":"integer"} | {"maximum":16,"minimum":0} | dedicated_or_conditional_ui | tools |
| `max_output_tokens` | 768 | {"type":"integer"} | {"maximum":2048,"minimum":128} | dedicated_or_conditional_ui | prompt |
| `context_tokens` | 2400 | {"type":"integer"} | {"maximum":8000,"minimum":128} | dedicated_or_conditional_ui | context |
| `top_k` | 5 | {"type":"integer"} | {"maximum":50,"minimum":1} | dedicated_or_conditional_ui | classic_rag |
| `require_sources` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | prompt |
| `citation_policy` | "corpus" | {"enum":["corpus","corpus_or_calculator"],"type":"string"} | {} | dedicated_or_conditional_ui | prompt |
| `memory` | null | {"anyOf":[{"$ref":"#/$defs/MemoryConfig"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | memory |
| `max_iterations` | 3 | {"type":"integer"} | {"maximum":8,"minimum":1} | dedicated_or_conditional_ui | architecture |
| `reviewer_model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | prompt |
| `review_prompt` | "Verifica correttezza, completezza e rispetto della richiesta. Accetta solo una risposta adeguata." | {"type":"string"} | {"maxLength":12000} | dedicated_or_conditional_ui | prompt |
| `on_limit` | "abstain" | {"enum":["abstain","last_answer"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |

## raglab.agent_models.MCPToolsConfig

Responsabile proposto: **tools**. Campi diretti: 4. Fonte: `src/raglab/agent_models.py:91`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `connection_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{32}$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | tools |
| `allowed_tools` | factory / schema annidato | {"items":{"type":"string"},"type":"array"} | {"maxItems":100} | dedicated_or_conditional_ui | tools |
| `allow_writes` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | tools |
| `tools_selection` | "all" | {"enum":["all","selected"],"type":"string"} | {} | dedicated_or_conditional_ui | tools |

## raglab.agent_models.MergeConfig

Responsabile proposto: **context**. Campi diretti: 1. Fonte: `src/raglab/agent_models.py:98`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `top_k` | 20 | {"type":"integer"} | {"maximum":200,"minimum":1} | dedicated_or_conditional_ui | context |

## raglab.agent_models.RouterConfig

Responsabile proposto: **architecture**. Campi diretti: 11. Fonte: `src/raglab/agent_models.py:44`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `prompt` | "Scegli il percorso più adatto alla domanda." | {"type":"string"} | {"maxLength":12000} | dedicated_or_conditional_ui | prompt |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | prompt |
| `mode` | "llm" | {"enum":["llm","keywords","jev","laya"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |
| `route_a` | "Ricerca nei documenti" | {"type":"string"} | {"maxLength":200,"minLength":1} | dedicated_or_conditional_ui | architecture |
| `route_b` | "Altra elaborazione" | {"type":"string"} | {"maxLength":200,"minLength":1} | dedicated_or_conditional_ui | architecture |
| `keywords` | factory / schema annidato | {"items":{"type":"string"},"type":"array"} | {"maxItems":100} | dedicated_or_conditional_ui | architecture |
| `max_output_tokens` | 256 | {"type":"integer"} | {"maximum":1024,"minimum":128} | api_or_graph_json_no_dedicated_control | prompt |
| `connection_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{32}$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | tools |
| `decision_model` | "jev-latest" | {"type":"string"} | {"maxLength":200,"minLength":1} | dedicated_or_conditional_ui | architecture |
| `confidence_threshold` | 0.6 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | architecture |
| `fallback` | "b" | {"enum":["a","b"],"type":"string"} | {} | dedicated_or_conditional_ui | architecture |

## raglab.agent_models.ToolsConfig

Responsabile proposto: **tools**. Campi diretti: 2. Fonte: `src/raglab/agent_models.py:75`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `enabled` | factory / schema annidato | {"items":{"enum":["search","read_document","calculator"],"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | tools |
| `custom_tools` | factory / schema annidato | {"items":{"type":"string"},"type":"array"} | {"maxItems":100} | dedicated_or_conditional_ui | tools |

## raglab.agent_tools.Connection

Responsabile proposto: **tools**. Campi diretti: 9. Fonte: `src/raglab/agent_tools.py:80`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | obbligatorio | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | tools |
| `url` | obbligatorio | {"type":"string"} | {"maxLength":2000} | dedicated_or_conditional_ui | tools |
| `protocol` | "2025-11-25" | {"type":"string"} | {"pattern":"^(2025-03-26\|2025-06-18\|2025-11-25\|2026-07-28)$"} | dedicated_or_conditional_ui | tools |
| `token` | factory / schema annidato | {"type":"string"} | {} | user_secret_only | system |
| `auth` | "bearer" | {"enum":["bearer","oauth"],"type":"string"} | {} | dedicated_or_conditional_ui | tools |
| `provider` | "custom" | {"type":"string"} | {"maxLength":80} | dedicated_or_conditional_ui | tools |
| `client_id` | "" | {"type":"string"} | {"maxLength":1000} | dedicated_or_conditional_ui | tools |
| `client_secret` | factory / schema annidato | {"type":"string"} | {} | user_secret_only | system |
| `scope` | "" | {"type":"string"} | {"maxLength":2000} | dedicated_or_conditional_ui | tools |

## raglab.api.ChunkingRequest

Responsabile proposto: **chunking**. Campi diretti: 6. Fonte: `src/raglab/api.py:29`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `config` | obbligatorio | {"$ref":"#/$defs/ChunkConfig"} | {} | request_or_api; see request map | chunking |
| `document_name` | null | {"anyOf":[{"maxLength":300,"type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | chunking |
| `max_calls` | 50 | {"type":"integer"} | {"maximum":100,"minimum":1} | request_or_api; see request map | chunking |
| `max_tokens` | 500000 | {"type":"integer"} | {"maximum":2000000,"minimum":1} | request_or_api; see request map | chunking |
| `source_index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | request_or_api; see request map | chunking |
| `activate` | true | {"type":"boolean"} | {} | request_or_api; see request map | chunking |

## raglab.api.GraphRequest

Responsabile proposto: **architecture**. Campi diretti: 6. Fonte: `src/raglab/api.py:62`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `graph` | obbligatorio | {"$ref":"#/$defs/Graph"} | {} | request_or_api; see request map | architecture |
| `index_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{64}$","type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | architecture |
| `generate` | true | {"type":"boolean"} | {} | request_or_api; see request map | architecture |
| `max_api_calls` | 12 | {"type":"integer"} | {"maximum":30,"minimum":1} | request_or_api; see request map | architecture |
| `conversation_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{32}$","type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | architecture |
| `conversation_revision` | null | {"anyOf":[{"minimum":0,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | architecture |

## raglab.api.QueryRequest

Responsabile proposto: **architecture**. Campi diretti: 19. Fonte: `src/raglab/api.py:39`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `question` | obbligatorio | {"type":"string"} | {"maxLength":4000,"minLength":1} | request_or_api; see request map | analyst |
| `top_k` | 5 | {"type":"integer"} | {"maximum":20,"minimum":1} | request_or_api; see request map | classic_rag |
| `context_tokens` | 2400 | {"type":"integer"} | {"maximum":8000,"minimum":128} | request_or_api; see request map | context |
| `document_name` | null | {"anyOf":[{"maxLength":300,"type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | classic_rag |
| `benchmark_id` | null | {"anyOf":[{"maxLength":100,"type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | evaluation |
| `generate` | true | {"type":"boolean"} | {} | request_or_api; see request map | architecture |
| `mode` | "bm25" | {"type":"string"} | {"pattern":"^(bm25\|dense\|hybrid)$"} | request_or_api; see request map | classic_rag |
| `candidate_k` | 20 | {"type":"integer"} | {"maximum":100,"minimum":1} | request_or_api; see request map | classic_rag |
| `rrf_k` | 60 | {"type":"integer"} | {"maximum":1000,"minimum":1} | request_or_api; see request map | classic_rag |
| `min_score` | null | {"anyOf":[{"minimum":-1,"type":"number"},{"type":"null"}]} | {} | request_or_api; see request map | classic_rag |
| `max_per_document` | null | {"anyOf":[{"maximum":100,"minimum":1,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | classic_rag |
| `section_contains` | null | {"anyOf":[{"maxLength":200,"minLength":1,"type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | classic_rag |
| `graph` | null | {"anyOf":[{"$ref":"#/$defs/Graph"},{"type":"null"}]} | {} | request_or_api; see request map | architecture |
| `index_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{64}$","type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | architecture |
| `max_api_calls` | 12 | {"type":"integer"} | {"maximum":30,"minimum":1} | request_or_api; see request map | coordinator |
| `max_estimated_tokens` | 100000 | {"type":"integer"} | {"maximum":500000,"minimum":1000} | request_or_api; see request map | coordinator |
| `conversation_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{32}$","type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | memory |
| `conversation_revision` | null | {"anyOf":[{"minimum":0,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | memory |
| `rewrite` | null | {"anyOf":[{"$ref":"#/$defs/RewriteConfig"},{"type":"null"}]} | {} | request_or_api; see request map | query |

## raglab.api.SaveGraphRequest

Responsabile proposto: **assembler**. Campi diretti: 2. Fonte: `src/raglab/api.py:72`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `graph` | obbligatorio | {"$ref":"#/$defs/Graph"} | {} | request_or_api; see request map | assembler |
| `name` | obbligatorio | {"type":"string"} | {"maxLength":80,"minLength":1} | request_or_api; see request map | assembler |

## raglab.datasets.DatasetRequest

Responsabile proposto: **evaluation**. Campi diretti: 3. Fonte: `src/raglab/datasets.py:46`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | obbligatorio | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | evaluation |
| `index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | dedicated_or_conditional_ui | evaluation |
| `questions` | obbligatorio | {"items":{"$ref":"#/$defs/Item"},"type":"array"} | {"maxItems":200,"minItems":1} | dedicated_or_conditional_ui | evaluation |

## raglab.datasets.Evidence

Responsabile proposto: **evaluation**. Campi diretti: 2. Fonte: `src/raglab/datasets.py:16`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `document_name` | obbligatorio | {"type":"string"} | {"maxLength":300,"minLength":1} | request_or_api; see request map | evaluation |
| `quote` | obbligatorio | {"type":"string"} | {"maxLength":16000,"minLength":1} | request_or_api; see request map | evaluation |

## raglab.datasets.ImportRequest

Responsabile proposto: **evaluation**. Campi diretti: 4. Fonte: `src/raglab/datasets.py:52`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | obbligatorio | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | evaluation |
| `index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | dedicated_or_conditional_ui | evaluation |
| `format` | "json" | {"enum":["json","csv"],"type":"string"} | {} | dedicated_or_conditional_ui | evaluation |
| `content` | obbligatorio | {"type":"string"} | {"maxLength":2000000,"minLength":1} | dedicated_or_conditional_ui | evaluation |

## raglab.datasets.Item

Responsabile proposto: **evaluation**. Campi diretti: 9. Fonte: `src/raglab/datasets.py:21`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `id` | obbligatorio | {"type":"string"} | {"maxLength":100,"minLength":1} | api_or_graph_json_no_dedicated_control | evaluation |
| `question` | obbligatorio | {"type":"string"} | {"maxLength":4000,"minLength":1} | dedicated_or_conditional_ui | evaluation |
| `expected_answer` | "" | {"type":"string"} | {"maxLength":16000} | dedicated_or_conditional_ui | evaluation |
| `answerable` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | evaluation |
| `split` | "dev" | {"enum":["dev","test"],"type":"string"} | {} | dedicated_or_conditional_ui | evaluation |
| `language` | "it" | {"type":"string"} | {"maxLength":30} | api_or_graph_json_no_dedicated_control | evaluation |
| `category` | "custom" | {"type":"string"} | {"maxLength":100} | api_or_graph_json_no_dedicated_control | evaluation |
| `evidence_sets` | [] | {"items":{"items":{"$ref":"#/$defs/SourceRange"},"type":"array"},"type":"array"} | {"maxItems":20} | api_or_graph_json_no_dedicated_control | evaluation |
| `sources` | factory / schema annidato | {"items":{"$ref":"#/$defs/Evidence"},"type":"array"} | {"maxItems":20} | dedicated_or_conditional_ui | evaluation |

## raglab.decisions.DecisionConnection

Responsabile proposto: **tools**. Campi diretti: 9. Fonte: `src/raglab/decisions.py:18`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | obbligatorio | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | tools |
| `url` | obbligatorio | {"type":"string"} | {"maxLength":2000} | dedicated_or_conditional_ui | tools |
| `protocol` | "2025-11-25" | {"type":"string"} | {"pattern":"^(2025-03-26\|2025-06-18\|2025-11-25\|2026-07-28)$"} | dedicated_or_conditional_ui | tools |
| `token` | factory / schema annidato | {"type":"string"} | {} | user_secret_only | system |
| `auth` | "bearer" | {"enum":["bearer","oauth"],"type":"string"} | {} | dedicated_or_conditional_ui | tools |
| `provider` | obbligatorio | {"type":"string"} | {"pattern":"^(jev\|laya)$"} | dedicated_or_conditional_ui | tools |
| `client_id` | "" | {"type":"string"} | {"maxLength":1000} | dedicated_or_conditional_ui | tools |
| `client_secret` | factory / schema annidato | {"type":"string"} | {} | user_secret_only | system |
| `scope` | "" | {"type":"string"} | {"maxLength":2000} | dedicated_or_conditional_ui | tools |

## raglab.embeddings.EmbeddingConfig

Responsabile proposto: **models**. Campi diretti: 15. Fonte: `src/raglab/embeddings.py:26`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `model` | "qwen/qwen3-embedding-8b" | {"type":"string"} | {"pattern":"^[^\\s/]+/[^\\s]+$"} | dedicated_or_conditional_ui | models |
| `provider` | "deepinfra/us" | {"type":"string"} | {} | dedicated_or_conditional_ui | models |
| `dimensions` | 4096 | {"type":"integer"} | {"maximum":65536,"minimum":1} | dedicated_or_conditional_ui | models |
| `query_template` | "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: {}" | {"type":"string"} | {} | dedicated_or_conditional_ui | models |
| `send_dimensions` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | models |
| `multimodal_mode` | "text" | {"enum":["text","image","joint"],"type":"string"} | {} | dedicated_or_conditional_ui | models |
| `max_image_bytes` | 4194304 | {"type":"integer"} | {"maximum":20971520,"minimum":1024} | api_or_graph_json_no_dedicated_control | models |
| `cache_revision` | "qwen3-retrieval-v1" | {"type":"string"} | {} | api_or_graph_json_no_dedicated_control | models |
| `max_input_bytes` | 32000 | {"type":"integer"} | {} | api_or_graph_json_no_dedicated_control | models |
| `max_batch_bytes` | 24000 | {"type":"integer"} | {} | api_or_graph_json_no_dedicated_control | models |
| `batch_size` | 16 | {"type":"integer"} | {"maximum":64,"minimum":1} | api_or_graph_json_no_dedicated_control | models |
| `max_index_calls` | 50 | {"type":"integer"} | {"maximum":100,"minimum":1} | api_or_graph_json_no_dedicated_control | models |
| `max_index_token_estimate` | 500000 | {"type":"integer"} | {"minimum":1} | api_or_graph_json_no_dedicated_control | models |
| `price_per_million_snapshot` | 0.01 | {"anyOf":[{"type":"number"},{"type":"null"}]} | {} | api_or_graph_json_no_dedicated_control | models |
| `price_date` | "2026-10-29" | {"type":"string"} | {} | api_or_graph_json_no_dedicated_control | models |

## raglab.endpoint_tools.EndpointTool

Responsabile proposto: **tools**. Campi diretti: 6. Fonte: `src/raglab/endpoint_tools.py:22`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | obbligatorio | {"type":"string"} | {"maxLength":64,"minLength":1,"pattern":"^[a-zA-Z][a-zA-Z0-9_]*$"} | dedicated_or_conditional_ui | tools |
| `description` | obbligatorio | {"type":"string"} | {"maxLength":2000,"minLength":1} | dedicated_or_conditional_ui | tools |
| `url` | obbligatorio | {"type":"string"} | {"maxLength":2000} | dedicated_or_conditional_ui | tools |
| `input_schema` | factory / schema annidato | {"additionalProperties":true,"type":"object"} | {} | dedicated_or_conditional_ui | tools |
| `timeout_seconds` | 15 | {"type":"number"} | {"maximum":60,"minimum":1} | dedicated_or_conditional_ui | tools |
| `token` | null | {"anyOf":[{"format":"password","type":"string","writeOnly":true},{"type":"null"}]} | {} | user_secret_only | system |

## raglab.endpoint_tools.ToolTest

Responsabile proposto: **tools**. Campi diretti: 1. Fonte: `src/raglab/endpoint_tools.py:187`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `arguments` | factory / schema annidato | {"additionalProperties":true,"type":"object"} | {} | dedicated_or_conditional_ui | tools |

## raglab.experiments.Axis

Responsabile proposto: **evaluation**. Campi diretti: 3. Fonte: `src/raglab/experiments.py:45`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `node_id` | obbligatorio | {"type":"string"} | {"maxLength":80,"minLength":1} | dedicated_or_conditional_ui | evaluation |
| `field` | obbligatorio | {"type":"string"} | {"maxLength":120,"pattern":"^[a-zA-Z_][a-zA-Z0-9_]*(\\.[a-zA-Z_][a-zA-Z0-9_]*)*$"} | dedicated_or_conditional_ui | evaluation |
| `values` | obbligatorio | {"items":{},"type":"array"} | {"maxItems":8,"minItems":1} | dedicated_or_conditional_ui | evaluation |

## raglab.experiments.SearchRequest

Responsabile proposto: **evaluation**. Campi diretti: 13. Fonte: `src/raglab/experiments.py:51`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | "Confronto parametri" | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | evaluation |
| `index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | dedicated_or_conditional_ui | evaluation |
| `dataset_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | dedicated_or_conditional_ui | evaluation |
| `graph` | obbligatorio | {"$ref":"#/$defs/Graph"} | {} | dedicated_or_conditional_ui | evaluation |
| `axes` | obbligatorio | {"items":{"$ref":"#/$defs/Axis"},"type":"array"} | {"maxItems":6,"minItems":1} | dedicated_or_conditional_ui | evaluation |
| `objective` | "evidence_recall_at_5" | {"enum":["evidence_recall_at_5","ndcg_at_k","mrr_at_k","precision_at_k","context_evidence_recall","faithfulness","answer_relevance","answer_correctness"],"type":"string"} | {} | dedicated_or_conditional_ui | evaluation |
| `evaluation_k` | 5 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | evaluation |
| `max_variants` | 32 | {"type":"integer"} | {"maximum":128,"minimum":1} | dedicated_or_conditional_ui | evaluation |
| `max_runs` | 300 | {"type":"integer"} | {"maximum":2000,"minimum":1} | dedicated_or_conditional_ui | evaluation |
| `max_api_calls` | 100 | {"type":"integer"} | {"maximum":2000,"minimum":0} | dedicated_or_conditional_ui | evaluation |
| `max_estimated_tokens` | 1000000 | {"type":"integer"} | {"maximum":10000000,"minimum":1000} | dedicated_or_conditional_ui | evaluation |
| `per_query_calls` | 12 | {"type":"integer"} | {"maximum":30,"minimum":1} | dedicated_or_conditional_ui | evaluation |
| `validate_test` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | evaluation |

## raglab.generation.LLMConfig

Responsabile proposto: **models**. Campi diretti: 8. Fonte: `src/raglab/generation.py:38`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `base_url` | "https://openrouter.ai/api/v1" | {"const":"https://openrouter.ai/api/v1","type":"string"} | {} | request_or_api; see request map | models |
| `model` | "qwen/qwen3.7-flash" | {"type":"string"} | {"pattern":"^[^\\s/]+/[^\\s]+$"} | request_or_api; see request map | models |
| `api_key` | obbligatorio | {"type":"string"} | {} | user_secret_only | system |
| `timeout_seconds` | 60 | {"type":"number"} | {"exclusiveMinimum":0,"maximum":300} | request_or_api; see request map | models |
| `max_output_tokens` | 768 | {"type":"integer"} | {"exclusiveMinimum":0} | request_or_api; see request map | models |
| `max_total_tokens` | 12000 | {"type":"integer"} | {"exclusiveMinimum":0} | request_or_api; see request map | models |
| `reasoning_enabled` | false | {"anyOf":[{"type":"boolean"},{"type":"null"}]} | {} | request_or_api; see request map | models |
| `providers` | [] | {"items":{"type":"string"},"type":"array"} | {} | request_or_api; see request map | models |

## raglab.graphs.Graph

Responsabile proposto: **assembler**. Campi diretti: 6. Fonte: `src/raglab/graphs.py:28`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `schema_version` | 1 | {"const":1,"type":"integer"} | {} | request_or_api; see request map | assembler |
| `kind` | obbligatorio | {"enum":["ingestion","query"],"type":"string"} | {} | request_or_api; see request map | assembler |
| `nodes` | obbligatorio | {"items":{"$ref":"#/$defs/Node"},"type":"array"} | {"maxItems":64} | request_or_api; see request map | assembler |
| `edges` | obbligatorio | {"items":{"$ref":"#/$defs/Edge"},"type":"array"} | {"maxItems":192} | request_or_api; see request map | assembler |
| `layout` | factory / schema annidato | {"additionalProperties":true,"type":"object"} | {} | request_or_api; see request map | assembler |
| `result_node` | null | {"anyOf":[{"type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | assembler |

## raglab.import_api.IndexRequest

Responsabile proposto: **chunking**. Campi diretti: 4. Fonte: `src/raglab/import_api.py:39`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `chunking` | factory / schema annidato | {"$ref":"#/$defs/ChunkConfig"} | {} | request_or_api; see request map | chunking |
| `collection_mode` | "replace" | {"type":"string"} | {"pattern":"^(replace\|append)$"} | request_or_api; see request map | documents |
| `max_embedding_calls` | 50 | {"type":"integer"} | {"maximum":100,"minimum":1} | request_or_api; see request map | chunking |
| `max_embedding_tokens` | 500000 | {"type":"integer"} | {"maximum":5000000,"minimum":1000} | request_or_api; see request map | chunking |

## raglab.import_api.ParseRequest

Responsabile proposto: **documents**. Campi diretti: 3. Fonte: `src/raglab/import_api.py:32`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `config` | null | {"anyOf":[{"$ref":"#/$defs/ParseConfig"},{"type":"null"}]} | {} | request_or_api; see request map | documents |
| `max_calls` | null | {"anyOf":[{"maximum":500,"minimum":0,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | documents |
| `max_tokens` | null | {"anyOf":[{"maximum":5000000,"minimum":1000,"type":"integer"},{"type":"null"}]} | {} | request_or_api; see request map | documents |

## raglab.import_api.ReparseRequest

Responsabile proposto: **documents**. Campi diretti: 2. Fonte: `src/raglab/import_api.py:47`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `index_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{64}$","type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | documents |
| `document_names` | factory / schema annidato | {"items":{"type":"string"},"type":"array"} | {"maxItems":30} | request_or_api; see request map | documents |

## raglab.knowledge.agent.GraphAgentConfig

Responsabile proposto: **graph_rag**. Campi diretti: 22. Fonte: `src/raglab/knowledge/agent.py:60`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `allowed_search_modes` | ["local","community","hybrid","paths"] | {"items":{"enum":["local","community","hybrid","paths"],"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `allowed_seed_modes` | ["lexical","dense","hybrid"] | {"items":{"enum":["lexical","dense","hybrid"],"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `allowed_traversals` | ["bfs","dfs","weighted","pagerank"] | {"items":{"enum":["bfs","dfs","weighted","pagerank"],"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `allowed_chunk_modes` | ["none","bm25","dense","hybrid"] | {"items":{"enum":["none","bm25","dense","hybrid"],"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `max_top_k` | 20 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_candidates` | 40 | {"type":"integer"} | {"maximum":200,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_seed_k` | 8 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_hops` | 3 | {"type":"integer"} | {"maximum":6,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `max_visited_nodes` | 120 | {"type":"integer"} | {"maximum":500,"minimum":2} | dedicated_or_conditional_ui | graph_rag |
| `max_visited_edges` | 500 | {"type":"integer"} | {"maximum":3000,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_neighbors` | 20 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_community_k` | 4 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_paths` | 3 | {"type":"integer"} | {"maximum":10,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `path_search_budget` | 1500 | {"type":"integer"} | {"maximum":10000,"minimum":50} | dedicated_or_conditional_ui | graph_rag |
| `catalog_nodes` | 12 | {"type":"integer"} | {"maximum":40,"minimum":2} | dedicated_or_conditional_ui | graph_rag |
| `catalog_edges` | 20 | {"type":"integer"} | {"maximum":80,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `catalog_communities` | 4 | {"type":"integer"} | {"maximum":20,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `max_catalog_bytes` | 5000 | {"type":"integer"} | {"maximum":20000,"minimum":1500} | dedicated_or_conditional_ui | graph_rag |
| `max_output_tokens` | 1024 | {"type":"integer"} | {"maximum":2048,"minimum":256} | dedicated_or_conditional_ui | graph_rag |
| `on_error` | "stop" | {"enum":["stop","manual"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `instructions` | "" | {"type":"string"} | {"maxLength":1500} | dedicated_or_conditional_ui | graph_rag |

## raglab.knowledge.api.BuildRequest

Responsabile proposto: **graph_rag**. Campi diretti: 5. Fonte: `src/raglab/knowledge/api.py:45`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | request_or_api; see request map | graph_rag |
| `config` | obbligatorio | {"$ref":"#/$defs/BuildConfig"} | {} | request_or_api; see request map | graph_rag |
| `max_api_calls` | 50 | {"type":"integer"} | {"maximum":500,"minimum":1} | request_or_api; see request map | graph_rag |
| `max_estimated_tokens` | 200000 | {"type":"integer"} | {"maximum":5000000,"minimum":1000} | request_or_api; see request map | graph_rag |
| `max_seconds` | 300 | {"type":"integer"} | {"maximum":900,"minimum":30} | request_or_api; see request map | graph_rag |

## raglab.knowledge.api.VectorRequest

Responsabile proposto: **graph_rag**. Campi diretti: 3. Fonte: `src/raglab/knowledge/api.py:54`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `max_api_calls` | 50 | {"type":"integer"} | {"maximum":500,"minimum":1} | request_or_api; see request map | graph_rag |
| `max_estimated_tokens` | 500000 | {"type":"integer"} | {"maximum":5000000,"minimum":1000} | request_or_api; see request map | graph_rag |
| `max_seconds` | 300 | {"type":"integer"} | {"maximum":900,"minimum":30} | request_or_api; see request map | graph_rag |

## raglab.knowledge.models.BuildConfig

Responsabile proposto: **graph_rag**. Campi diretti: 37. Fonte: `src/raglab/knowledge/models.py:13`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `method` | "cooccurrence" | {"enum":["structure","cooccurrence","llm_open","llm_schema"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `document_names` | [] | {"items":{"type":"string"},"type":"array"} | {"maxItems":100} | dedicated_or_conditional_ui | graph_rag |
| `max_chunks` | null | {"anyOf":[{"maximum":2000,"minimum":1,"type":"integer"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `sampling` | "first" | {"enum":["first","uniform"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `include_structure` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | graph_rag |
| `include_cooccurrence` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | graph_rag |
| `term_mode` | "technical" | {"enum":["technical","capitalized","keywords","custom"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `custom_terms` | [] | {"items":{"type":"string"},"type":"array"} | {"maxItems":100} | dedicated_or_conditional_ui | graph_rag |
| `stopwords` | [] | {"items":{"type":"string"},"type":"array"} | {"maxItems":200} | dedicated_or_conditional_ui | graph_rag |
| `cooccurrence_window` | "sentence" | {"enum":["sentence","chunk"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `min_mentions` | 1 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_entities_per_chunk` | 12 | {"type":"integer"} | {"maximum":40,"minimum":2} | dedicated_or_conditional_ui | graph_rag |
| `max_relations_per_chunk` | 20 | {"type":"integer"} | {"maximum":80,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `entity_types` | ["CONCEPT","API","CLASS","FUNCTION","LIBRARY","PARAMETER"] | {"items":{"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `relation_types` | ["USES","PART_OF","RETURNS","DEPENDS_ON","CONFIGURES","RAISES"] | {"items":{"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `aliases` | factory / schema annidato | {"additionalProperties":{"type":"string"},"type":"object"} | {"maxProperties":100} | dedicated_or_conditional_ui | graph_rag |
| `merge_case` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | graph_rag |
| `merge_by_type` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | graph_rag |
| `directed_relations` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | graph_rag |
| `require_relation_mentions` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | graph_rag |
| `min_confidence` | 0.5 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `gleaning_passes` | 0 | {"type":"integer"} | {"maximum":2,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `cache_revision` | "v1" | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | graph_rag |
| `extraction_output_tokens` | 2048 | {"type":"integer"} | {"maximum":4096,"minimum":512} | dedicated_or_conditional_ui | graph_rag |
| `instructions` | "" | {"type":"string"} | {"maxLength":2000} | dedicated_or_conditional_ui | graph_rag |
| `community_method` | "louvain" | {"enum":["components","louvain","label_propagation"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `community_resolution` | 1 | {"type":"number"} | {"maximum":4,"minimum":0.1} | dedicated_or_conditional_ui | graph_rag |
| `community_levels` | 1 | {"type":"integer"} | {"maximum":4,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `random_seed` | 42 | {"type":"integer"} | {"maximum":2147483647,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `summary_mode` | "extractive" | {"enum":["extractive","llm","none"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `max_summary_calls` | 4 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `community_source_chunks` | 4 | {"type":"integer"} | {"maximum":10,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `summary_output_tokens` | 512 | {"type":"integer"} | {"maximum":1536,"minimum":128} | dedicated_or_conditional_ui | graph_rag |
| `max_nodes` | 3000 | {"type":"integer"} | {"maximum":10000,"minimum":10} | dedicated_or_conditional_ui | graph_rag |
| `max_edges` | 12000 | {"type":"integer"} | {"maximum":50000,"minimum":10} | dedicated_or_conditional_ui | graph_rag |
| `evidence_limit` | 3 | {"type":"integer"} | {"maximum":10,"minimum":1} | dedicated_or_conditional_ui | graph_rag |

## raglab.knowledge.models.GraphRetrievalConfig

Responsabile proposto: **graph_rag**. Campi diretti: 45. Fonte: `src/raglab/knowledge/models.py:134`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `mode` | "graph" | {"const":"graph","type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `top_k` | 10 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `context_tokens` | 2400 | {"type":"integer"} | {"exclusiveMinimum":0} | dedicated_or_conditional_ui | context |
| `filters` | factory / schema annidato | {"additionalProperties":{"type":"string"},"type":"object"} | {} | dedicated_or_conditional_ui | graph_rag |
| `candidate_k` | 20 | {"type":"integer"} | {"maximum":200,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `rrf_k` | 60 | {"type":"integer"} | {"maximum":1000,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `min_score` | null | {"anyOf":[{"minimum":-1,"type":"number"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `max_per_document` | null | {"anyOf":[{"maximum":100,"minimum":1,"type":"integer"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `section_contains` | null | {"anyOf":[{"maxLength":200,"minLength":1,"type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `knowledge_graph_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{64}$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `search_mode` | "local" | {"enum":["local","community","hybrid","paths"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `seed_mode` | "lexical" | {"enum":["lexical","dense","hybrid"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `seed_k` | 4 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `seed_kinds` | [] | {"items":{"enum":["entity","section","chunk","document"],"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `seed_entity_types` | [] | {"items":{"type":"string"},"type":"array"} | {"maxItems":50} | dedicated_or_conditional_ui | graph_rag |
| `traversal` | "bfs" | {"enum":["bfs","dfs","weighted","pagerank"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `direction` | "both" | {"enum":["out","in","both"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `max_hops` | 2 | {"type":"integer"} | {"maximum":6,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `max_visited_nodes` | 80 | {"type":"integer"} | {"maximum":500,"minimum":2} | dedicated_or_conditional_ui | graph_rag |
| `max_visited_edges` | 300 | {"type":"integer"} | {"maximum":3000,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `max_neighbors` | 12 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `relation_types` | [] | {"items":{"type":"string"},"type":"array"} | {"maxItems":50} | dedicated_or_conditional_ui | graph_rag |
| `allowed_kinds` | [] | {"items":{"enum":["entity","section","chunk","document"],"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | graph_rag |
| `min_edge_weight` | 0 | {"type":"number"} | {"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `min_confidence` | 0 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `hop_decay` | 0.75 | {"type":"number"} | {"exclusiveMinimum":0,"maximum":1} | dedicated_or_conditional_ui | graph_rag |
| `edge_weighting` | "weight" | {"enum":["uniform","weight","confidence"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `hub_penalty` | 0.3 | {"type":"number"} | {"maximum":2,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `pagerank_alpha` | 0.85 | {"type":"number"} | {"exclusiveMaximum":1,"exclusiveMinimum":0} | dedicated_or_conditional_ui | graph_rag |
| `pagerank_iterations` | 100 | {"type":"integer"} | {"maximum":300,"minimum":10} | dedicated_or_conditional_ui | graph_rag |
| `pagerank_tolerance` | 1e-06 | {"type":"number"} | {"maximum":0.01,"minimum":1e-09} | dedicated_or_conditional_ui | graph_rag |
| `community_level` | 0 | {"type":"integer"} | {"maximum":3,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `community_k` | 3 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `community_query_weight` | 0.5 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `community_only` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | graph_rag |
| `path_source` | null | {"anyOf":[{"type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `path_target` | null | {"anyOf":[{"type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | graph_rag |
| `max_paths` | 3 | {"type":"integer"} | {"maximum":10,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `path_metric` | "hops" | {"enum":["hops","inverse_weight"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `path_search_budget` | 1500 | {"type":"integer"} | {"maximum":10000,"minimum":50} | dedicated_or_conditional_ui | graph_rag |
| `max_chunks_per_node` | 2 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | graph_rag |
| `chunk_text_weight` | 0.3 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | graph_rag |
| `chunk_mode` | "none" | {"enum":["none","bm25","dense","hybrid"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `chunk_scope` | "graph" | {"enum":["graph","index"],"type":"string"} | {} | dedicated_or_conditional_ui | graph_rag |
| `graph_weight` | 0.7 | {"type":"number"} | {"exclusiveMaximum":1,"exclusiveMinimum":0} | dedicated_or_conditional_ui | graph_rag |

## raglab.memory_api.CreateConversation

Responsabile proposto: **memory**. Campi diretti: 3. Fonte: `src/raglab/memory_api.py:12`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | request_or_api; see request map | memory |
| `title` | "Nuova conversazione" | {"type":"string"} | {"maxLength":80,"minLength":1} | request_or_api; see request map | memory |
| `config` | factory / schema annidato | {"$ref":"#/$defs/MemoryConfig"} | {} | request_or_api; see request map | memory |

## raglab.memory_api.UpdateConversation

Responsabile proposto: **memory**. Campi diretti: 3. Fonte: `src/raglab/memory_api.py:19`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `revision` | obbligatorio | {"type":"integer"} | {"minimum":0} | request_or_api; see request map | memory |
| `title` | obbligatorio | {"type":"string"} | {"maxLength":80,"minLength":1} | request_or_api; see request map | memory |
| `config` | obbligatorio | {"$ref":"#/$defs/MemoryConfig"} | {} | request_or_api; see request map | memory |

## raglab.models.ChunkConfig

Responsabile proposto: **chunking**. Campi diretti: 10. Fonte: `src/raglab/models.py:83`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `strategy` | "tokens" | {"enum":["tokens","characters","sentences","paragraphs","recursive","structure","code","semantic","parent_child","sentence_window"],"type":"string"} | {} | dedicated_or_conditional_ui | chunking |
| `max_tokens` | 384 | {"type":"integer"} | {"maximum":480,"minimum":8} | dedicated_or_conditional_ui | chunking |
| `overlap` | 48 | {"type":"integer"} | {"minimum":0} | dedicated_or_conditional_ui | chunking |
| `tokenizer_revision` | "614241f622f53c4eeff9890bdc4f31cfecc418b3" | {"type":"string"} | {} | api_or_graph_json_no_dedicated_control | chunking |
| `character_size` | 1200 | {"type":"integer"} | {"maximum":16000,"minimum":32} | dedicated_or_conditional_ui | chunking |
| `parent_tokens` | 1536 | {"type":"integer"} | {"maximum":4096,"minimum":64} | dedicated_or_conditional_ui | chunking |
| `window_sentences` | 1 | {"type":"integer"} | {"maximum":5,"minimum":0} | dedicated_or_conditional_ui | chunking |
| `semantic_threshold` | 0.25 | {"type":"number"} | {"maximum":2,"minimum":0} | dedicated_or_conditional_ui | chunking |
| `semantic_min_tokens` | 64 | {"type":"integer"} | {"maximum":480,"minimum":8} | dedicated_or_conditional_ui | chunking |
| `semantic_buffer` | 0 | {"type":"integer"} | {"maximum":2,"minimum":0} | dedicated_or_conditional_ui | chunking |

## raglab.models.RetrievalConfig

Responsabile proposto: **classic_rag**. Campi diretti: 9. Fonte: `src/raglab/models.py:134`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `mode` | "bm25" | {"enum":["bm25","dense","hybrid"],"type":"string"} | {} | dedicated_or_conditional_ui | classic_rag |
| `top_k` | 5 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | classic_rag |
| `context_tokens` | 2400 | {"type":"integer"} | {"exclusiveMinimum":0} | dedicated_or_conditional_ui | context |
| `filters` | factory / schema annidato | {"additionalProperties":{"type":"string"},"type":"object"} | {} | dedicated_or_conditional_ui | classic_rag |
| `candidate_k` | 20 | {"type":"integer"} | {"maximum":200,"minimum":1} | dedicated_or_conditional_ui | classic_rag |
| `rrf_k` | 60 | {"type":"integer"} | {"maximum":1000,"minimum":1} | dedicated_or_conditional_ui | classic_rag |
| `min_score` | null | {"anyOf":[{"minimum":-1,"type":"number"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | classic_rag |
| `max_per_document` | null | {"anyOf":[{"maximum":100,"minimum":1,"type":"integer"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | classic_rag |
| `section_contains` | null | {"anyOf":[{"maxLength":200,"minLength":1,"type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | classic_rag |

## raglab.pdf_models.ParseConfig

Responsabile proposto: **documents**. Campi diretti: 24. Fonte: `src/raglab/pdf_models.py:14`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `mode` | "layout" | {"enum":["text","layout","vision","openrouter_pdf"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `table_detection` | "auto" | {"enum":["auto","lines","text","none"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `markdown_tables` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | documents |
| `table_strategy` | "header_rows" | {"enum":["markdown","header_rows","key_value","json","html","dual","plain"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `header_policy` | "first_rows" | {"enum":["first_rows","none","explicit"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `header_rows` | 1 | {"type":"integer"} | {"maximum":5,"minimum":1} | dedicated_or_conditional_ui | documents |
| `explicit_headers` | [] | {"items":{"type":"string"},"type":"array"} | {} | dedicated_or_conditional_ui | documents |
| `rows_per_block` | 1 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | documents |
| `fill_merged_cells` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | documents |
| `image_strategy` | "description" | {"enum":["description","description_ocr","ocr","caption","regions","skip"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `image_source` | "auto" | {"enum":["auto","embedded","page"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `image_context_chars` | 1000 | {"type":"integer"} | {"maximum":5000,"minimum":0} | dedicated_or_conditional_ui | documents |
| `min_image_area` | 0.01 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | documents |
| `ocr` | "auto" | {"enum":["off","auto","all"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `min_text_chars` | 32 | {"type":"integer"} | {"maximum":500,"minimum":0} | dedicated_or_conditional_ui | documents |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | documents |
| `output_adapter` | "json" | {"enum":["json","markdown","text","auto"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `pdf_engine` | "native" | {"enum":["native","cloudflare-ai","mistral-ocr"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `max_output_tokens` | 4096 | {"type":"integer"} | {"maximum":16384,"minimum":256} | dedicated_or_conditional_ui | documents |
| `max_pages` | 50 | {"type":"integer"} | {"maximum":300,"minimum":1} | dedicated_or_conditional_ui | documents |
| `dpi` | 144 | {"type":"integer"} | {"maximum":216,"minimum":72} | dedicated_or_conditional_ui | documents |
| `max_image_side` | 1600 | {"type":"integer"} | {"maximum":3000,"minimum":512} | dedicated_or_conditional_ui | documents |
| `on_error` | "stop" | {"enum":["stop","skip"],"type":"string"} | {} | dedicated_or_conditional_ui | documents |
| `cache_revision` | "pdf-elements-v1" | {"type":"string"} | {"maxLength":100,"minLength":1} | dedicated_or_conditional_ui | documents |

## raglab.pdf_models.ParsingDefaults

Responsabile proposto: **documents**. Campi diretti: 3. Fonte: `src/raglab/pdf_models.py:45`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `config` | factory / schema annidato | {"$ref":"#/$defs/ParseConfig"} | {} | dedicated_or_conditional_ui | documents |
| `max_calls` | 30 | {"type":"integer"} | {"maximum":500,"minimum":0} | dedicated_or_conditional_ui | documents |
| `max_tokens` | 300000 | {"type":"integer"} | {"maximum":5000000,"minimum":1000} | dedicated_or_conditional_ui | documents |

## raglab.pipeline_models.GenerateConfig

Responsabile proposto: **prompt**. Campi diretti: 2. Fonte: `src/raglab/pipeline_models.py:37`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | prompt |
| `max_output_tokens` | 768 | {"type":"integer"} | {"maximum":2048,"minimum":128} | dedicated_or_conditional_ui | prompt |

## raglab.pipeline_models.HyDEConfig

Responsabile proposto: **query**. Campi diretti: 3. Fonte: `src/raglab/pipeline_models.py:19`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `max_words` | 120 | {"type":"integer"} | {"maximum":250,"minimum":40} | dedicated_or_conditional_ui | query |
| `language` | "en" | {"enum":["auto","en","it"],"type":"string"} | {} | dedicated_or_conditional_ui | query |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | query |

## raglab.pipeline_models.MMRConfig

Responsabile proposto: **context**. Campi diretti: 2. Fonte: `src/raglab/pipeline_models.py:25`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `top_k` | 5 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | context |
| `lambda_mult` | 0.7 | {"type":"number"} | {"maximum":1,"minimum":0} | dedicated_or_conditional_ui | context |

## raglab.pipeline_models.MemoryConfig

Responsabile proposto: **memory**. Campi diretti: 23. Fonte: `src/raglab/pipeline_models.py:42`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `strategy` | "window" | {"enum":["none","buffer","window","token_window","summary","summary_window","retrieval","hybrid"],"type":"string"} | {} | dedicated_or_conditional_ui | memory |
| `window_turns` | 6 | {"type":"integer"} | {"maximum":50,"minimum":1} | dedicated_or_conditional_ui | memory |
| `buffer_overflow` | "error" | {"enum":["error","trim_oldest"],"type":"string"} | {} | dedicated_or_conditional_ui | memory |
| `lookback_turns` | 40 | {"type":"integer"} | {"maximum":200,"minimum":1} | dedicated_or_conditional_ui | memory |
| `max_history_tokens` | 1600 | {"type":"integer"} | {"maximum":6000,"minimum":128} | dedicated_or_conditional_ui | memory |
| `max_history_bytes` | 5000 | {"type":"integer"} | {"maximum":24000,"minimum":500} | dedicated_or_conditional_ui | memory |
| `max_turn_tokens` | 600 | {"type":"integer"} | {"maximum":4000,"minimum":64} | dedicated_or_conditional_ui | memory |
| `include_assistant` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | memory |
| `exclude_abstentions` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | memory |
| `max_age_days` | null | {"anyOf":[{"maximum":3650,"minimum":1,"type":"integer"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | memory |
| `retrieval_mode` | "bm25" | {"enum":["bm25","dense","hybrid"],"type":"string"} | {} | dedicated_or_conditional_ui | memory |
| `retrieval_top_k` | 4 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | memory |
| `recent_turns` | 2 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | memory |
| `rrf_k` | 60 | {"type":"integer"} | {"maximum":1000,"minimum":1} | dedicated_or_conditional_ui | memory |
| `embedding_text_chars` | 1000 | {"type":"integer"} | {"maximum":3000,"minimum":100} | dedicated_or_conditional_ui | memory |
| `max_embedding_calls` | 8 | {"type":"integer"} | {"maximum":50,"minimum":1} | dedicated_or_conditional_ui | memory |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | memory |
| `summary_trigger_turns` | 6 | {"type":"integer"} | {"maximum":50,"minimum":1} | dedicated_or_conditional_ui | memory |
| `summary_batch_turns` | 12 | {"type":"integer"} | {"maximum":50,"minimum":1} | dedicated_or_conditional_ui | memory |
| `summary_output_tokens` | 512 | {"type":"integer"} | {"maximum":1536,"minimum":128} | dedicated_or_conditional_ui | memory |
| `summary_context_tokens` | 600 | {"type":"integer"} | {"maximum":2000,"minimum":64} | dedicated_or_conditional_ui | memory |
| `summary_input_bytes` | 6500 | {"type":"integer"} | {"maximum":16000,"minimum":1500} | dedicated_or_conditional_ui | memory |
| `cache_revision` | "v1" | {"type":"string"} | {"maxLength":80,"minLength":1} | dedicated_or_conditional_ui | memory |

## raglab.pipeline_models.MultiQueryConfig

Responsabile proposto: **query**. Campi diretti: 4. Fonte: `src/raglab/pipeline_models.py:12`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `count` | 2 | {"type":"integer"} | {"maximum":4,"minimum":1} | dedicated_or_conditional_ui | query |
| `include_original` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | query |
| `language` | "en" | {"enum":["auto","en","it"],"type":"string"} | {} | dedicated_or_conditional_ui | query |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | query |

## raglab.pipeline_models.RerankConfig

Responsabile proposto: **context**. Campi diretti: 4. Fonte: `src/raglab/pipeline_models.py:30`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `top_k` | 5 | {"type":"integer"} | {"maximum":20,"minimum":1} | dedicated_or_conditional_ui | context |
| `model` | "qwen/qwen3-reranker-8b" | {"type":"string"} | {"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$"} | dedicated_or_conditional_ui | context |
| `max_documents` | 50 | {"type":"integer"} | {"maximum":100,"minimum":1} | dedicated_or_conditional_ui | context |
| `max_input_bytes` | 60000 | {"type":"integer"} | {"maximum":200000,"minimum":1000} | dedicated_or_conditional_ui | context |

## raglab.pipeline_models.RewriteConfig

Responsabile proposto: **query**. Campi diretti: 8. Fonte: `src/raglab/pipeline_models.py:70`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `model` | null | {"anyOf":[{"maxLength":150,"pattern":"^[^\\s/]+/[^\\s]+$","type":"string"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | query |
| `mode` | "contextual" | {"enum":["contextual","always"],"type":"string"} | {} | dedicated_or_conditional_ui | query |
| `language` | "auto" | {"enum":["auto","en","it"],"type":"string"} | {} | dedicated_or_conditional_ui | query |
| `max_words` | 120 | {"type":"integer"} | {"maximum":300,"minimum":20} | dedicated_or_conditional_ui | query |
| `max_output_tokens` | 768 | {"type":"integer"} | {"maximum":1536,"minimum":256} | dedicated_or_conditional_ui | query |
| `on_error` | "stop" | {"enum":["stop","original"],"type":"string"} | {} | dedicated_or_conditional_ui | query |
| `on_ambiguity` | "stop" | {"enum":["stop","original"],"type":"string"} | {} | dedicated_or_conditional_ui | query |
| `memory` | null | {"anyOf":[{"$ref":"#/$defs/MemoryConfig"},{"type":"null"}]} | {} | dedicated_or_conditional_ui | memory |

## raglab.platform.Login

Responsabile proposto: **system**. Campi diretti: 3. Fonte: `src/raglab/platform.py:30`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `username` | obbligatorio | {"type":"string"} | {"maxLength":60,"minLength":3,"pattern":"^[a-zA-Z0-9_.@-]+$"} | dedicated_or_conditional_ui | system |
| `password` | obbligatorio | {"type":"string"} | {"maxLength":256,"minLength":10} | user_secret_only | system |
| `claim_existing` | false | {"type":"boolean"} | {} | dedicated_or_conditional_ui | system |

## raglab.platform.SaveSettings

Responsabile proposto: **system**. Campi diretti: 4. Fonte: `src/raglab/platform.py:37`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `settings` | obbligatorio | {"$ref":"#/$defs/UserSettings"} | {} | dedicated_or_conditional_ui | system |
| `key_action` | "keep" | {"enum":["keep","replace","remove"],"type":"string"} | {} | dedicated_or_conditional_ui | system |
| `api_key` | "" | {"type":"string"} | {"maxLength":2048} | user_secret_only | system |
| `persist_key` | true | {"type":"boolean"} | {} | dedicated_or_conditional_ui | system |

## raglab.technical_export.ExportRequest

Responsabile proposto: **assembler**. Campi diretti: 7. Fonte: `src/raglab/technical_export.py:21`.

| Campo | Default | Tipo / valori | Vincoli | Accesso UI | Responsabile |
| --- | --- | --- | --- | --- | --- |
| `name` | "La mia pipeline" | {"type":"string"} | {"maxLength":100} | request_or_api; see request map | assembler |
| `graph` | obbligatorio | {"$ref":"#/$defs/Graph"} | {} | request_or_api; see request map | assembler |
| `index_id` | obbligatorio | {"type":"string"} | {"pattern":"^[0-9a-f]{64}$"} | request_or_api; see request map | assembler |
| `conversation_id` | null | {"anyOf":[{"pattern":"^[0-9a-f]{32}$","type":"string"},{"type":"null"}]} | {} | request_or_api; see request map | assembler |
| `generate` | true | {"type":"boolean"} | {} | request_or_api; see request map | assembler |
| `max_api_calls` | 12 | {"type":"integer"} | {"maximum":30,"minimum":1} | request_or_api; see request map | assembler |
| `max_estimated_tokens` | 100000 | {"type":"integer"} | {"maximum":500000,"minimum":1000} | request_or_api; see request map | assembler |

## Parametri delle operazioni HTTP

[Schema completo delle operazioni](parametri-operazioni-api.json).

| Operazione | Campo | Posizione | Responsabile | Autorità |
| --- | --- | --- | --- | --- |
| POST /api/mcp/connections/{identifier}/authorize | identifier | path | tools | resource_selector_or_bounded_operation |
| GET /api/mcp/oauth/callback | state | query | system | user_authentication_flow_only |
| GET /api/mcp/oauth/callback | code | query | system | user_authentication_flow_only |
| GET /api/mcp/oauth/callback | error | query | system | user_authentication_flow_only |
| DELETE /api/mcp/connections/{identifier} | identifier | path | tools | resource_selector_or_bounded_operation |
| POST /api/mcp/connections/{identifier}/inspect | identifier | path | tools | resource_selector_or_bounded_operation |
| POST /api/tools/endpoints/{identifier} | identifier | path | tools | resource_selector_or_bounded_operation |
| POST /api/tools/endpoints/{identifier}/delete | identifier | path | tools | resource_selector_or_bounded_operation |
| POST /api/tools/endpoints/{identifier}/test | identifier | path | tools | resource_selector_or_bounded_operation |
| DELETE /api/decisions/connections/{identifier} | identifier | path | tools | resource_selector_or_bounded_operation |
| GET /api/graphs/template/{name} | name | path | assembler | resource_selector_or_bounded_operation |
| GET /api/graphs/template/{name} | rewrite | query | assembler | resource_selector_or_bounded_operation |
| GET /api/graphs/{graph_id} | graph_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id}/nodes/{node_id} | run_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id}/nodes/{node_id} | node_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/indexes/{index_id} | index_id | path | assembler | resource_selector_or_bounded_operation |
| POST /api/indexes/{index_id}/activate | index_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id} | run_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/executions/{identifier} | identifier | path | coordinator | resource_selector_or_bounded_operation |
| GET /api/executions/{identifier} | after | query | coordinator | resource_selector_or_bounded_operation |
| POST /api/executions/{identifier}/cancel | identifier | path | coordinator | resource_selector_or_bounded_operation |
| GET /api/executions/{identifier}/logs | identifier | path | coordinator | resource_selector_or_bounded_operation |
| POST /api/datasets/pilot | body.index_id | application/json | evaluation | open_schema; inspect endpoint logic |
| GET /api/datasets/{identifier} | identifier | path | evaluation | resource_selector_or_bounded_operation |
| GET /api/datasets/{identifier}/inspect | identifier | path | evaluation | resource_selector_or_bounded_operation |
| GET /api/datasets/{identifier}/inspect | index_id | query | evaluation | resource_selector_or_bounded_operation |
| GET /api/experiments/{identifier} | identifier | path | evaluation | resource_selector_or_bounded_operation |
| POST /api/experiments/{identifier}/cancel | identifier | path | evaluation | resource_selector_or_bounded_operation |
| POST /api/experiments/{identifier}/recommendation | identifier | path | evaluation | resource_selector_or_bounded_operation |
| POST /api/runs/{run_id}/judge | run_id | path | evaluation | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id}/source/{label} | run_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id}/source/{label} | label | path | assembler | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id}/chunks/{chunk_id}/source | run_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id}/chunks/{chunk_id}/source | chunk_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/runs/{run_id}/export | run_id | path | assembler | resource_selector_or_bounded_operation |
| GET /api/knowledge | index_id | query | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/jobs/{job_id} | job_id | path | graph_rag | resource_selector_or_bounded_operation |
| POST /api/knowledge/jobs/{job_id}/cancel | job_id | path | graph_rag | resource_selector_or_bounded_operation |
| POST /api/knowledge/jobs/{job_id}/run | job_id | path | graph_rag | resource_selector_or_bounded_operation |
| POST /api/knowledge/{graph_id}/activate | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id} | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id} | limit | query | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id} | focus | query | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/find | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/find | text | query | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/nodes/{node_id} | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/nodes/{node_id} | node_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/source/{chunk_id} | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/source/{chunk_id} | chunk_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/source/{chunk_id} | start | query | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/source/{chunk_id} | end | query | graph_rag | resource_selector_or_bounded_operation |
| GET /api/knowledge/{graph_id}/export | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| POST /api/knowledge/{graph_id}/vectors/plan | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| POST /api/knowledge/{graph_id}/vectors | graph_id | path | graph_rag | resource_selector_or_bounded_operation |
| GET /api/conversations | index_id | query | memory | resource_selector_or_bounded_operation |
| GET /api/conversations/{identifier} | identifier | path | memory | resource_selector_or_bounded_operation |
| POST /api/conversations/{identifier}/settings | identifier | path | memory | resource_selector_or_bounded_operation |
| GET /api/conversations/{identifier}/export | identifier | path | memory | resource_selector_or_bounded_operation |
| POST /api/documents/upload | files | multipart | documents | selected_corpus_only |
| GET /api/imports/{identifier} | identifier | path | documents | resource_selector_or_bounded_operation |
| POST /api/imports/{identifier}/plan | identifier | path | documents | resource_selector_or_bounded_operation |
| POST /api/imports/{identifier}/parse | identifier | path | documents | resource_selector_or_bounded_operation |
| POST /api/imports/{identifier}/index | identifier | path | documents | resource_selector_or_bounded_operation |
| GET /api/assets/{artifact} | artifact | path | documents | resource_selector_or_bounded_operation |
| GET /api/documents/{index_id}/{document_id}/original | index_id | path | documents | resource_selector_or_bounded_operation |
| GET /api/documents/{index_id}/{document_id}/original | document_id | path | documents | resource_selector_or_bounded_operation |
| GET /api/advisor/jobs/{identifier} | identifier | path | coordinator | resource_selector_or_bounded_operation |
| GET /api/advisor/jobs/{identifier} | after | query | coordinator | resource_selector_or_bounded_operation |
| POST /api/advisor/jobs/{identifier}/cancel | identifier | path | coordinator | resource_selector_or_bounded_operation |
| POST /api/advisor/jobs/{identifier}/resume | identifier | path | coordinator | resource_selector_or_bounded_operation |
| POST /api/advisor/jobs/{identifier}/build | identifier | path | coordinator | resource_selector_or_bounded_operation |
| GET /api/advisor/jobs/{identifier}/design | identifier | path | coordinator | resource_selector_or_bounded_operation |
| GET /api/advisor/jobs/{identifier}/export | identifier | path | coordinator | resource_selector_or_bounded_operation |
| POST /api/auth/{action} | action | path | system | resource_selector_or_bounded_operation |

## Avvio, variabili e CLI

[Opzioni CLI complete](parametri-cli.json), [nomi delle variabili supportate](configurazione-avvio.json). Non sono stati letti i valori.

I nomi di credenziali documentano l’interfaccia di configurazione; non danno a un agente il permesso di leggerne o modificarne il valore. RAG_LLM_ENABLE_THINKING è una variabile rifiutata/deprecata, non una scelta supportata.
