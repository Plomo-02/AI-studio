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


def _strip_it_branches(source: str) -> str:
    """Strip tr(...) calls and explicit Italian ternary true-branches (`it ? ... :`)."""
    out: list[str] = []
    i = 0
    n = len(source)
    cond_re = re.compile(
        r"(?:\blocale\s*===\s*'it'|\bisItalianUi\(\)|\bisIt|\bit)\s*\?"
    )
    en_cond_re = re.compile(r"\blocale\s*===\s*'en'\s*\?")

    def skip_expr(pos: int) -> int:
        depth = 0
        quote: str | None = None
        escaped = False
        while pos < n:
            ch = source[pos]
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
                elif ch in "({[":
                    depth += 1
                elif ch in ")}]":
                    if depth == 0:
                        return pos
                    depth -= 1
                elif ch == ":" and depth == 0:
                    return pos
            pos += 1
        return pos

    while i < n:
        # Check for locale === 'en' ? <en> : <it>
        if source[i] == "l":
            m_en = en_cond_re.match(source, i)
            if m_en and (i == 0 or not (source[i - 1].isalnum() or source[i - 1] in "_$")):
                out.append("/*EN*/ ")
                pos = skip_expr(m_en.end())
                out.append(source[m_en.end() : pos])
                if pos < n and source[pos] == ":":
                    # Skip the Italian else-branch up to delimiter at depth 0
                    p = pos + 1
                    depth = 0
                    quote = None
                    escaped = False
                    while p < n:
                        ch = source[p]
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
                            elif ch in "({[":
                                depth += 1
                            elif ch in ")}]":
                                if depth == 0:
                                    break
                                depth -= 1
                            elif ch in ",;\n" and depth == 0:
                                break
                        p += 1
                    i = p
                    continue
        if source[i] in ("l", "i"):
            m_it = cond_re.match(source, i)
            if m_it and (i == 0 or not (source[i - 1].isalnum() or source[i - 1] in "_$")):
                end_true = skip_expr(m_it.end())
                out.append("/*IT*/")
                i = end_true
                continue
        out.append(source[i])
        i += 1
    return "".join(out)


def test_frontend_core_tsx_has_no_untranslated_italian_leakage() -> None:
    frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
    src_dir = frontend_dir / "src"
    leak_re = re.compile(
        r"\b("
        r"Aggiungi|Annulla|Applica|Apri|Attiva|Carica|Cerca|Chiudi|Chiarimento|Completata|"
        r"Confronta|Confronto|Connetti|Contesto|Dimensioni|Documento|Documenti|Domanda|Domande|Elimina|"
        r"Esegui|Esporta|Impossibile|Impostazioni|Indicizzazione|Interrotta|Interrotto|Modello|Modifica|"
        r"Nessun|Nessuna|Nessuno|Operazione|Parametri|Percorso|Perché|Ripristina|Risposta|Risposte|"
        r"Risultati|Salva|Scarica|Scegli|Scheda|Seleziona|Solo retrieval|Strumenti|Verifica|"
        r"collegata|collegate|selezionati|scritture attive|sola lettura|Flusso attivo|"
        r"variabili ambiente|strategia salvata|livello attivo"
        r")\b"
    )
    index_html = (frontend_dir / "index.html").read_text(encoding="utf-8")
    assert 'lang="en"' in index_html
    assert not leak_re.search(index_html), f"Italian text found in frontend/index.html: {index_html}"

    # Static IT/EN dictionary definitions allowed in dedicated helper modules.
    dict_starts = (
        "stateLabels:",
        "portLabels:",
        "const SECTION_METADATA:",
        "const STRATEGY_LABELS",
        "const JOB_PHASE_LABELS",
        "const MEMORY_LABELS",
        "const OBJECTIVES",
        "const STATUSES",
        "const EVENT_LABELS",
    )
    files = sorted(
        p
        for p in [*src_dir.glob("*.tsx"), *src_dir.glob("*.ts")]
        if "__tests__" not in p.parts
    )
    leaks: list[str] = []
    for path in files:
        filename = path.name
        stripped = _strip_it_branches(_strip_tr_calls(path.read_text(encoding="utf-8")))
        in_it_dict = False
        dict_depth = 0
        for idx, raw_line in enumerate(stripped.splitlines(), 1):
            line = raw_line.strip()
            if not line or line.startswith(("//", "/*", "*")):
                continue
            if not in_it_dict and any(tok in line for tok in dict_starts):
                in_it_dict = True
                dict_depth = line.count("{") - line.count("}")
                if dict_depth <= 0 and "{" in line:
                    in_it_dict = False
                continue
            if in_it_dict:
                dict_depth += line.count("{") - line.count("}")
                if dict_depth <= 0:
                    in_it_dict = False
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


def test_all_catalogs_defaults_and_errors_respect_locale(lab) -> None:
    index, store, counter, _ = lab
    app = create_app(store.root, counter=counter)
    client = TestClient(app)

    # Chunking catalog
    chunk_en = client.get("/api/chunking/catalog").json()
    chunk_it = client.get("/api/chunking/catalog?locale=it").json()
    chunk_hdr_it = client.get("/api/chunking/catalog", headers={"X-UI-Locale": "it"}).json()
    for item in chunk_en:
        _assert_no_italian(item["label"])
        _assert_no_italian(item["description"])
    assert chunk_it[0]["label"] != chunk_en[0]["label"] or (
        chunk_it[0]["description"] != chunk_en[0]["description"]
    )
    assert chunk_hdr_it == chunk_it

    # Knowledge catalog
    kg_en = client.get("/api/knowledge/catalog").json()
    kg_it = client.get("/api/knowledge/catalog?locale=it").json()
    for m in kg_en["methods"]:
        _assert_no_italian(m["label"])
        _assert_no_italian(m["description"])
    assert kg_it["methods"][0]["description"] != kg_en["methods"][0]["description"]

    # MCP catalog
    mcp_en = client.get("/api/mcp/catalog").json()
    mcp_it = client.get("/api/mcp/catalog?locale=it").json()
    for entry in mcp_en:
        _assert_no_italian(entry.get("description", ""))
    assert mcp_it[0]["description"] != mcp_en[0]["description"]

    # Advisor catalog
    adv_en = client.get("/api/advisor/catalog").json()
    adv_it = client.get("/api/advisor/catalog?locale=it").json()
    for role in adv_en["roles"]:
        _assert_no_italian(role.get("label", ""))
    assert adv_it["roles"][0]["label"] != adv_en["roles"][0]["label"]

    # Conversations default title
    conv_en = client.post("/api/conversations", json={"index_id": index.id})
    assert conv_en.status_code == 200, conv_en.text
    assert conv_en.json()["title"] == "New conversation"
    conv_it = client.post(
        "/api/conversations", json={"index_id": index.id}, headers={"X-UI-Locale": "it"}
    )
    assert conv_it.status_code == 200, conv_it.text
    assert conv_it.json()["title"] == "Nuova conversazione"

    # Graph draft default name
    draft_en = client.put(
        "/api/graphs/draft",
        json={"graph": {"schema_version": 1, "kind": "query", "nodes": [], "edges": [], "layout": {}}},
    )
    assert draft_en.status_code == 200, draft_en.text
    assert draft_en.json()["draft"]["name"] == "My pipeline"
    draft_it = client.put(
        "/api/graphs/draft",
        json={"graph": {"schema_version": 1, "kind": "query", "nodes": [], "edges": [], "layout": {}}},
        headers={"X-UI-Locale": "it"},
    )
    assert draft_it.status_code == 200, draft_it.text
    assert draft_it.json()["draft"]["name"] == "La mia pipeline"

    # 404/422 errors honor X-UI-Locale
    err_en = client.delete("/api/providers/nonexistent-id-123")
    err_it = client.delete("/api/providers/nonexistent-id-123", headers={"X-UI-Locale": "it"})
    assert err_en.status_code == 404 and "not found" in err_en.json()["detail"].lower()
    assert err_it.status_code == 404 and "non trovato" in err_it.json()["detail"].lower()

    # Persisted /api/ui-preferences drives default locale when no query/header is passed
    prefs = client.put("/api/ui-preferences", json={"locale": "it"})
    assert prefs.status_code == 200, prefs.text
    err_persisted_it = client.delete("/api/providers/nonexistent-id-123")
    assert err_persisted_it.status_code == 404
    assert "non trovato" in err_persisted_it.json()["detail"].lower()
    # Explicit X-UI-Locale header overrides persisted workspace preference
    err_override_en = client.delete("/api/providers/nonexistent-id-123", headers={"X-UI-Locale": "en"})
    assert err_override_en.status_code == 404
    assert "not found" in err_override_en.json()["detail"].lower()
