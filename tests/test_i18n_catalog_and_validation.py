"""Regression tests for Ticket 02: localized graph catalog & validation messages."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from raglab.api import create_app

ITALIAN_MARKERS = (
    "Modalità",
    "indicizza",
    "mancante",
    "collegato",
    "domanda",
    "Impossibile",
    "Nessun",
    "profilo",
    "richiede",
    "Compatibil",
)


def _assert_no_italian(text: str) -> None:
    lowered = text.lower()
    for marker in ITALIAN_MARKERS:
        assert marker.lower() not in lowered, f"Unexpected Italian text {marker!r} in {text!r}"


def test_graph_catalog_defaults_to_english_and_switches_to_italian(tmp_path) -> None:
    app = create_app(tmp_path)
    client = TestClient(app)

    res_en = client.get("/api/graphs/catalog")
    assert res_en.status_code == 200
    body_en = res_en.json()
    for item in body_en["nodes"]:
        _assert_no_italian(item.get("label", ""))
        _assert_no_italian(item.get("description", ""))
    for tpl in body_en["templates"]:
        _assert_no_italian(tpl.get("label", ""))

    res_it = client.get("/api/graphs/catalog?locale=it")
    assert res_it.status_code == 200
    body_it = res_it.json()
    by_type_en = {n["type"]: n for n in body_en["nodes"]}
    by_type_it = {n["type"]: n for n in body_it["nodes"]}
    assert by_type_it["query"]["description"] != by_type_en["query"]["description"]


def test_graph_validate_localizes_structural_errors_and_draft_warnings(tmp_path) -> None:
    app = create_app(tmp_path)
    client = TestClient(app)

    # Broken graph missing query input to retrieve -> produces structural error
    broken_graph = {
        "schema_version": 1,
        "kind": "query",
        "nodes": [
            {"id": "index", "type": "index_ref", "parameters": {}},
            {"id": "retrieve", "type": "retrieve", "parameters": {"mode": "bm25"}},
            {"id": "context", "type": "context", "parameters": {}},
            {"id": "generate", "type": "generate", "parameters": {}},
        ],
        "edges": [
            {"source": "index", "source_port": "index", "target": "retrieve", "target_port": "index"},
            {"source": "retrieve", "source_port": "evidence", "target": "context", "target_port": "evidence"},
            {"source": "context", "source_port": "context", "target": "generate", "target_port": "context"},
        ],
    }

    r_en = client.post("/api/graphs/validate", json={"graph": broken_graph, "generate": False})
    assert r_en.status_code == 200
    data_en = r_en.json()
    assert data_en["errors"]
    for err in data_en["errors"]:
        _assert_no_italian(err["message"])
    for warn in data_en["warnings"]:
        _assert_no_italian(warn)

    r_it = client.post(
        "/api/graphs/validate",
        json={"graph": broken_graph, "generate": False, "locale": "it"},
    )
    assert r_it.status_code == 200
    data_it = r_it.json()
    assert data_it["errors"]
    assert data_en["errors"][0]["message"] != data_it["errors"][0]["message"]


def test_graph_validate_localizes_provider_capability_warnings(tmp_path) -> None:
    app = create_app(tmp_path)
    client = TestClient(app)

    prof = client.post(
        "/api/providers",
        json={
            "id": "local-chat",
            "name": "Local Chat",
            "kind": "ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "capabilities": {
                "chat": True,
                "embeddings": True,
                "rerank": False,
                "vision": False,
                "late_chunking": False,
            },
        },
    )
    assert prof.status_code in (200, 201), prof.text
    prof_id = prof.json()["id"]

    graph = {
        "schema_version": 1,
        "kind": "query",
        "nodes": [
            {"id": "query", "type": "query", "parameters": {}},
            {"id": "index", "type": "index_ref", "parameters": {}},
            {"id": "retrieve", "type": "retrieve", "parameters": {"mode": "bm25"}},
            {"id": "rerank", "type": "rerank", "parameters": {"mode": "api_rerank", "provider_id": prof_id}},
            {"id": "context", "type": "context", "parameters": {}},
            {"id": "generate", "type": "generate", "parameters": {}},
        ],
        "edges": [
            {"source": "query", "source_port": "query", "target": "retrieve", "target_port": "query"},
            {"source": "index", "source_port": "index", "target": "retrieve", "target_port": "index"},
            {"source": "retrieve", "source_port": "evidence", "target": "rerank", "target_port": "evidence"},
            {"source": "query", "source_port": "query", "target": "rerank", "target_port": "query"},
            {"source": "rerank", "source_port": "evidence", "target": "context", "target_port": "evidence"},
            {"source": "context", "source_port": "context", "target": "generate", "target_port": "context"},
            {"source": "query", "source_port": "query", "target": "generate", "target_port": "query"},
        ],
    }

    r_en = client.post("/api/graphs/validate", json={"graph": graph, "generate": False, "locale": "en"})
    assert r_en.status_code == 200
    warnings_en = "\n".join(r_en.json()["warnings"])
    assert "does not support /rerank" in warnings_en
    _assert_no_italian(warnings_en)

    r_it = client.post("/api/graphs/validate", json={"graph": graph, "generate": False, "locale": "it"})
    assert r_it.status_code == 200
    warnings_it = "\n".join(r_it.json()["warnings"])
    assert "non supporta l'endpoint /rerank" in warnings_it


def _strip_tr_calls(source: str) -> str:
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        if source.startswith("tr(", i) and (i == 0 or not (source[i - 1].isalnum() or source[i - 1] in "_$")):
            i += 3
            depth = 1
            quote: str | None = None
            escaped = False
            while i < n and depth > 0:
                ch = source[i]
                if quote:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == quote:
                        quote = None
                else:
                    if ch in ("'", '"', "`"):
                        quote = ch
                    elif ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                i += 1
            out.append("tr(...)")
        else:
            out.append(source[i])
            i += 1
    return "".join(out)


def test_frontend_core_tsx_has_no_untranslated_italian_leakage() -> None:
    src_dir = Path(__file__).resolve().parent.parent / "frontend" / "src"
    leak_re = re.compile(
        r"\b("
        r"Aggiungi|Annulla|Applica|Apri|Attiva|Carica|Cerca|Chiudi|Chiarimento|Completata|"
        r"Confronta|Confronto|Connetti|Contesto|Documento|Documenti|Domanda|Domande|Elimina|"
        r"Esegui|Esporta|Impossibile|Impostazioni|Indicizzazione|Interrotta|Modello|Modifica|"
        r"Nessun|Nessuna|Nessuno|Parametri|Percorso|Perché|Ripristina|Risposta|Risposte|"
        r"Risultati|Salva|Scarica|Scegli|Scheda|Seleziona|Solo retrieval|Strumenti|Verifica"
        r")\b"
    )
    core_files = [
        "main.tsx",
        "GraphStudio.tsx",
        "NodePalette.tsx",
        "AgentFields.tsx",
        "GraphAgentFields.tsx",
        "DocumentsIngestionPanel.tsx",
        "SetupPanel.tsx",
        "ProviderProfilesPanel.tsx",
        "RunHistoryCompare.tsx",
        "ExperimentPanel.tsx",
        "GoldenDatasetPanel.tsx",
        "DatasetEditor.tsx",
        "MetricsGuide.tsx",
        "AdvisorPanel.tsx",
        "DesignReport.tsx",
        "ConversationPanel.tsx",
        "ConversationTopbar.tsx",
        "MCPConnections.tsx",
        "PythonToolsPanel.tsx",
        "SkillsPanel.tsx",
        "LiveTrace.tsx",
        "RewriteResult.tsx",
        "GraphAgentResult.tsx",
        "GraphRagPanel.tsx",
        "DecisionFields.tsx",
        "MemoryFields.tsx",
        "KnowledgeFields.tsx",
        "ConnectionFields.tsx",
        "ProviderOverrideField.tsx",
        "SearchablePicker.tsx",
        "ParsingDefaultsPanel.tsx",
        "ParsingFields.tsx",
        "ChunkPreview.tsx",
        "ChunkingPanel.tsx",
        "EndpointTools.tsx",
        "InlineResourceModal.tsx",
    ]
    leaks: list[str] = []
    for filename in core_files:
        stripped = _strip_tr_calls((src_dir / filename).read_text(encoding="utf-8"))
        in_it_branch = False
        for idx, raw_line in enumerate(stripped.splitlines(), 1):
            line = raw_line.strip()
            if not line or line.startswith(("//", "/*", "*")):
                continue
            if "locale === 'it'" in line or "it ?" in line or "stateLabels:" in line or "portLabels:" in line:
                in_it_branch = True
            elif ": {" in line and "locale === 'it'" not in line and in_it_branch:
                in_it_branch = False
            elif line in ("};", ");"):
                in_it_branch = False
            if in_it_branch or "locale === 'it'" in line:
                continue
            if leak_re.search(line):
                leaks.append(f"{filename}:{idx}: {line[:100]}")
    assert leaks == [], "Found untranslated Italian UI copy:\n" + "\n".join(leaks)


def test_validate_detailed_and_execution_plan_localize_en_and_it(tmp_path) -> None:
    from raglab.embeddings import EmbeddingConfig
    from raglab.graph_studio import execution_plan
    from raglab.graphs import Graph
    from raglab.storage import Store

    invalid_http_and_strategy = Graph.model_validate(
        {
            "kind": "query",
            "result_node": "agent",
            "nodes": [
                {"id": "http_1", "type": "http", "parameters": {}},
                {
                    "id": "agent",
                    "type": "agent",
                    "parameters": {"strategy_graph": {"nodes": "bad"}},
                },
            ],
            "edges": [
                {"source": "http_1", "source_port": "result", "target": "agent", "target_port": "data"}
            ],
        }
    )
    _, errs_en = invalid_http_and_strategy.validate_detailed(locale="en")
    _, errs_it = invalid_http_and_strategy.validate_detailed(locale="it")
    msgs_en = {e["code"]: e["message"] for e in errs_en}
    msgs_it = {e["code"]: e["message"] for e in errs_it}
    assert "select an HTTP endpoint" in msgs_en["missing_endpoint"]
    assert "seleziona un endpoint HTTP" in msgs_it["missing_endpoint"]
    assert "invalid strategy" in msgs_en["invalid_strategy"]
    assert "strategia non valida" in msgs_it["invalid_strategy"]

    store = Store(tmp_path / "plan-i18n")
    non_composable = Graph.model_validate(
        {
            "kind": "query",
            "nodes": [
                {"id": "q", "type": "query"},
                {"id": "idx", "type": "index_ref"},
                {"id": "ret", "type": "retrieve", "parameters": {"mode": "bm25"}},
                {"id": "rerank", "type": "rerank", "parameters": {"top_k": 2}},
                {"id": "mmr", "type": "mmr", "parameters": {"top_k": 4}},
                {"id": "ctx", "type": "context"},
                {"id": "gen", "type": "generate"},
            ],
            "edges": [
                {"source": "q", "source_port": "query", "target": "ret", "target_port": "query"},
                {"source": "idx", "source_port": "index", "target": "ret", "target_port": "index"},
                {"source": "ret", "source_port": "evidence", "target": "rerank", "target_port": "evidence"},
                {"source": "q", "source_port": "query", "target": "rerank", "target_port": "query"},
                {"source": "rerank", "source_port": "evidence", "target": "mmr", "target_port": "evidence"},
                {"source": "mmr", "source_port": "evidence", "target": "ctx", "target_port": "evidence"},
                {"source": "ctx", "source_port": "context", "target": "gen", "target_port": "context"},
                {"source": "q", "source_port": "query", "target": "gen", "target_port": "query"},
            ],
        }
    )
    plan_en = execution_plan(
        non_composable,
        None,
        store,
        EmbeddingConfig(),
        generate=True,
        max_api_calls=1,
        locale="en",
    )
    plan_it = execution_plan(
        non_composable,
        None,
        store,
        EmbeddingConfig(),
        generate=True,
        max_api_calls=1,
        locale="it",
    )
    joined_en = " | ".join(plan_en["warnings"])
    joined_it = " | ".join(plan_it["warnings"])
    assert "Estimated maximum API requests exceed the selected budget" in joined_en
    assert "To diversify after reranking, give MMR more candidates than its top-k" in joined_en
    _assert_no_italian(joined_en)
    assert "Il numero massimo di richieste previsto supera il budget scelto" in joined_it
    assert "Per diversificare dopo il reranking" in joined_it
