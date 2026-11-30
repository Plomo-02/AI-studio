"Portable technical handoff: executable graph, settings and contracts, without credentials."

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException
from pydantic import Field

from raglab.agent_models import NEW_PARAMETERS
from raglab.agent_tools import connection
from raglab.embeddings import EmbeddingConfig
from raglab.endpoint_tools import endpoint
from raglab.generation import DEFAULT_MODEL, ConfigurationError, LLMConfig
from raglab.graph_studio import node_catalog
from raglab.graphs import Graph
from raglab.models import Contract
from raglab.pipeline_models import PARAMETERS
from raglab.runtime import option


class ExportRequest(Contract):
    name: str = Field(default="La mia pipeline", max_length=100)
    graph: Graph
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    conversation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    generate: bool = True
    max_api_calls: int = Field(default=12, ge=1, le=30)
    max_estimated_tokens: int = Field(default=100000, ge=1000, le=500000)


def public_url(url):
    parts = urlsplit(url)
    sensitive = {
        "token",
        "api_key",
        "apikey",
        "key",
        "access_token",
        "auth",
        "authorization",
        "secret",
        "client_secret",
    }
    query = [
        (key, "REPLACE_WITH_SECRET" if key.lower() in sensitive else value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def block(value):
    # A longer fence also contains any user-authored Markdown fences inside prompts.
    text = json.dumps(value, ensure_ascii=False, indent=2)
    longest = max((len(part) for part in text.split("\n") if part and set(part) == {"`"}), default=3)
    fence = "`" * max(4, longest + 1)
    return f"{fence}json\n{text}\n{fence}"


def technical_document(body, store):
    graph = body.graph.normalized()
    order = graph.validate_graph()
    base = store.load_index(body.index_id)
    catalog = {n["type"]: n for n in node_catalog()}
    try:
        llm = LLMConfig.from_env().model_dump(mode="json")
    except ConfigurationError:
        llm = {"model": option("RAG_LLM_MODEL", DEFAULT_MODEL), "configuration": "Credenziali da configurare"}
    rows = [
        f"# Scheda tecnica — {body.name}",
        "",
        "## Obiettivo del documento",
        "",
        "Ricostruire questa pipeline conservando il comportamento e tutte le configurazioni. "
        "Il grafo JSON in fondo è la fonte dei collegamenti. I riferimenti agli indici e "
        "alle connessioni "
        "sono locali all’account: ricreare i servizi nel progetto di destinazione e rimapparne gli ID.",
        "",
        "## Contratto di esecuzione",
        "",
        f"- Hash del grafo: `{graph.semantic_hash()}`.",
        f"- Nodo risultato: `{graph.result_node or order[-1]}`.",
        "- Ordine dei predecessori del risultato: " + " → ".join(order) + ".",
        "- DAG esterno, massimo 64 nodi e 192 frecce; un solo collegamento per porta di ingresso.",
        "- I nodi scollegati dal risultato non vengono eseguiti. Una porta collegata che riceve null "
        "disattiva il ramo; una lista vuota di chunk resta invece un dato valido.",
        "- Seleziona risposta usa A se disponibile, poi B. Le unioni di evidenze deduplicano i chunk.",
        (
            "- La porta modello prevale sul modello locale. Gli agenti non ereditano tool "
            "attraverso domanda o risposta."
        ),
        (
            "- ReAct alterna azioni e osservazioni. Self-RAG richiede l’indice, recupera "
            "prima della bozza e applica la critica."
        ),
        "- Loop agentico ripete agente e revisore internamente: passa risposta, evidenze e feedback, "
        "si ferma all’accettazione o al limite configurato.",
        (
            "- L’arresto è cooperativo prima della prossima azione; le richieste già inviate "
            "terminano normalmente."
        ),
        "",
        "## Documenti e versioni di indice",
        "",
    ]
    references = [n for n in graph.nodes if n.type == "index_ref"]
    if not references:
        rows.append("Indice di base del workspace: `" + base.id + "`.")
    for node in references:
        index = store.load_index(node.parameters.get("index_id") or base.id)
        rows += [
            f"### {node.id}",
            f"Indice `{index.id}`; {len(index.documents)} documenti, {len(index.chunks)} chunk.",
            "Documenti: " + ", ".join(d.name for d in index.documents) + ".",
            "Configurazione del chunking:",
            block(index.chunk_config.model_dump(mode="json")),
        ]
    rows += [
        "",
        "## Modelli globali e limiti della run",
        "",
        block(
            {
                "generation": llm,
                "embedding": EmbeddingConfig.from_env().model_dump(mode="json"),
                "execute_generate_nodes": body.generate,
                "max_api_calls": body.max_api_calls,
                "max_estimated_tokens": body.max_estimated_tokens,
            }
        ),
        "Un modello nullo nel nodo usa il modello globale; una porta modello collegata ha precedenza.",
        "",
        "## Nodi e configurazioni effettive",
        "",
    ]
    for node in graph.nodes:
        definition = catalog[node.type]
        values = {**definition["defaults"], **node.parameters}
        model = NEW_PARAMETERS.get(node.type, PARAMETERS.get(node.type))
        if model is not None:
            values = model.model_validate(values).model_dump(mode="json")
        rows += [
            f"### {node.id} — {definition['label']}",
            definition["description"],
            "Stato nel piano: "
            + ("raggiunge il risultato." if node.id in order else "escluso dal risultato."),
            "Ingressi: "
            + "; ".join(
                f"{p}: {t}" + (" (opzionale)" if p in definition["optional_inputs"] else " (obbligatorio)")
                for p, t in definition["inputs"].items()
            ),
            "Uscite: " + "; ".join(f"{p}: {t}" for p, t in definition["outputs"].items()),
            block(values),
        ]
        if node.type == "tools":
            for identifier in values.get("custom_tools", []):
                tool = endpoint(store, identifier)
                tool["url"] = public_url(tool["url"])
                rows += [
                    "Tool HTTP personalizzato:",
                    block(
                        {
                            k: tool[k]
                            for k in ("id", "name", "description", "url", "input_schema", "timeout_seconds")
                        }
                    ),
                ]
        if node.type == "mcp_tools" and values.get("connection_id"):
            remote = connection(store, values["connection_id"])
            remote["url"] = public_url(remote["url"])
            rows += [
                "Servizio MCP da riconnettere nel progetto di destinazione:",
                block(
                    {k: remote.get(k) for k in ("id", "name", "url", "protocol", "auth", "provider", "scope")}
                ),
            ]
        if (
            node.type in {"decision", "router", "complexity_router"}
            and values.get("mode") in {"jev", "laya"}
            and values.get("connection_id")
        ):
            from raglab.decisions import connection as decision_connection

            remote = decision_connection(store, values["connection_id"])
            remote["url"] = public_url(remote["url"])
            rows += [
                "Decision model da riconnettere:",
                block(remote),
            ]
    rows += ["", "## Collegamenti espliciti", ""]
    rows.extend(f"- `{e.source}.{e.source_port}` → `{e.target}.{e.target_port}`." for e in graph.edges)
    rows += ["", "## Memoria e servizi esterni", ""]
    if body.conversation_id:
        session = store.load_conversation(body.conversation_id)
        if session["index_id"] != base.id:
            raise ValueError("La conversazione non appartiene all’indice di base")
        rows += [
            "Politica della chat selezionata; gli override dei singoli nodi hanno precedenza:",
            block(session["config"]),
        ]
    else:
        rows.append("Nessuna chat selezionata: non viene inclusa cronologia conversazionale.")
    rows += [
        (
            "I prompt completi sono nei parametri dei nodi. La memoria serve da contesto e "
            "non è una fonte citabile."
        ),
        "Configurare le credenziali esternamente: OpenRouter per generazione/embedding, "
        "TypeSafe per Jev, "
        "server locale per Laya, autorizzazioni OAuth/Bearer per MCP e token dei tool HTTP. "
        "Il documento non include token, chiavi API, client secret o contenuti della chat.",
        "",
        "## Verifiche da preservare nel codice di destinazione",
        "",
        "1. Validare porte, configurazioni e nodi obbligatori prima dell’esecuzione.",
        ("2. Verificare entrambi i rami dei router e l’esclusione degli agenti e tool sui rami inattivi."),
        (
            "3. Verificare limiti di passi, iterazioni, chiamate e token; non sostituire "
            "errori con risposte simulate."
        ),
        (
            "4. Conservare provenienza dei chunk e citazioni sul testo canonico, anche con "
            "parent/child e sentence window."
        ),
        (
            "5. Registrare input/output, modello effettivo, tool chiamati, consumi "
            "disponibili e motivo di arresto."
        ),
        (
            "6. Valutare su un dataset di domande: scegliere parametri sul dev e verificare "
            "il vincitore sul test separato."
        ),
        "",
        "## Grafo da ricostruire",
        "",
        block(graph.model_dump(mode="json")),
    ]
    return "\n\n".join(rows) + "\n"


def install(app, store):
    @app.post("/api/graphs/technical-export")
    def export(body: ExportRequest):
        try:
            return {"filename": "pipeline-scheda-tecnica.md", "markdown": technical_document(body, store)}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
