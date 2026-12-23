"""Observed corpus facts with explicit coverage, ranges and heuristic provenance."""

import re
from collections import Counter

from raglab.graph_studio import node_catalog
from raglab.models import digest


def corpus_profile(index):
    documents, samples, entities = [], [], Counter()
    ordered = sorted(index.documents, key=lambda d: (d.format, len(d.text), d.name))
    selected = (
        {
            ordered[round(i * (len(ordered) - 1) / max(1, min(8, len(ordered)) - 1))].id
            for i in range(min(8, len(ordered)))
        }
        if ordered
        else set()
    )
    remaining = 24000
    for document in ordered:
        text = document.text
        headings = re.findall(r"^(#{1,6})\s+(.+)$", text, re.M)
        identifiers = re.findall(r"\b(?:[A-Za-z]+_[A-Za-z_]+|[A-Z][a-z]+[A-Z][A-Za-z]*)\b", text)
        entry = {
            "id": document.id,
            "name": document.name,
            "format": document.format,
            "parser": document.parser,
            "characters": len(text),
            "canonical_hash": document.canonical_hash,
            "paragraphs": len([p for p in re.split(r"\n\s*\n", text) if p.strip()]),
            "heading_counts": dict(Counter(len(h) for h, _ in headings)),
            "code_fences": len(re.findall(r"^```", text, re.M)) // 2,
            "technical_identifiers": len(identifiers),
            "technicality_method": (
                "euristica: identificatori underscore/CamelCase, non classificazione certa"
            ),
            "images_markdown": len(re.findall(r"!\[[^\]]*\]\(", text)),
            "table_rows_markdown": len(re.findall(r"^\s*\|.+\|\s*$", text, re.M)),
            "units": len(document.units),
            "language": document.metadata.get("language"),
            "pages_with_text": len({u.page for u in document.units if u.page is not None}),
            "parse_report_available": bool(document.parse_report),
        }
        report = document.parse_report or {}
        entry["parsing_observations"] = {
            k: report[k]
            for k in ("pages", "tables", "images", "warnings", "coverage", "config")
            if k in report
        }
        documents.append(entry)
        if document.id not in selected:
            continue
        for offset in sorted({0, max(0, len(text) // 2 - 500), max(0, len(text) - 1000)}):
            excerpt = text[offset : offset + min(1000, remaining)]
            if not excerpt:
                continue
            remaining -= len(excerpt)
            samples.append(
                {
                    "ref": f"{document.id}:{offset}:{offset + len(excerpt)}",
                    "document_id": document.id,
                    "name": document.name,
                    "start": offset,
                    "end": offset + len(excerpt),
                    "text": excerpt,
                }
            )
            entities.update(re.findall(r"\b[A-Z][A-Za-z0-9_]{3,}\b", excerpt))
    result = {
        "index_id": index.id,
        "collection_id": index.collection_id,
        "documents": documents,
        "coverage": {
            "metadata_documents": len(documents),
            "sample_documents": len(selected),
            "sample_passages": len(samples),
            "sample_characters": 24000 - remaining,
            "semantic_classification": "non ancora eseguita",
        },
        "samples": samples,
        "entity_candidates": [
            {"text": term, "sample_mentions": count} for term, count in entities.most_common(40)
        ],
        "entity_method": "regex sul campione; non entita validate o relazioni semantiche",
        "ocr_accuracy": None,
        "ocr_note": "Precisione OCR non misurata; usare piano del file originale e verifica campione",
        "chunking": index.chunk_config.model_dump(mode="json"),
        "chunks": len(index.chunks),
    }
    result["hash"] = digest(result)
    return result


def compact_catalog():
    return [
        {
            "type": n["type"],
            "description": n["description"],
            "inputs": n["inputs"],
            "outputs": n["outputs"],
            "defaults": n["defaults"],
            "parameter_names": sorted(n["schema"].get("properties", {})),
            "extra_parameters_allowed": False,
            "optional_inputs": n["optional_inputs"],
        }
        for n in sorted(node_catalog(), key=lambda n: n["type"])
    ]


def catalog_fingerprint_matches(expected):
    current = compact_catalog()
    if digest(current) == expected:
        return True
    # Older snapshots serialized five agent types in set iteration order. Accept only
    # permutations of those exact unchanged entries, never a changed schema or capability.
    from itertools import permutations

    from raglab.agent_models import AGENTS

    by_type = {n["type"]: n for n in current}
    legacy = [by_type[n["type"]] for n in node_catalog()]
    positions = [i for i, n in enumerate(legacy) if n["type"] in AGENTS]
    for order in permutations(legacy[i] for i in positions):
        candidate = list(legacy)
        for position, node in zip(positions, order, strict=True):
            candidate[position] = node
        if digest(candidate) == expected:
            return True
    return False


def graph_assessment(graph, index, store):
    order = graph.validate_graph()
    from raglab.embeddings import EmbeddingConfig
    from raglab.graph_studio import execution_plan

    try:
        plan = execution_plan(graph, index, store, EmbeddingConfig.from_env(), generate=False)
    except ValueError as error:
        plan = {"error": str(error)}
    return {
        "graph": graph.model_dump(mode="json"),
        "hash": graph.semantic_hash(),
        "reachable_nodes": order,
        "plan": plan,
        "runtime_rules": [
            "retrieve esegue la ricerca; context NON esegue ricerca, deduplica/espande e applica il budget",
            "generate supporta il parametro opzionale prompt per personalizzare le istruzioni "
            "mantenendo fonti, citazioni e astensione;",
            "Per istruzioni personalizzate usare un nodo agent con parametro prompt, non inventare parametri",
            "I nomi dei parametri ammessi sono in parameter_names; "
            "describe_node restituisce lo schema completo",
            "Canvas DAG; agent_loop ha ciclo agente/revisore interno, non sottografo arbitrario",
            "Router passa null sul ramo inattivo; gli ingressi collegati ne propagano lo stato",
            "answer_merge seleziona A poi B, non sintetizza; evidence_merge unisce chunk",
            "MMR non riceve query; richiede vettori dei candidati",
            "Self-RAG richiede indice ed effettua retrieval iniziale BM25 e critica",
            "require_sources=True ammette astensione esplicita senza fonti; "
            "per calcolo puro usare citation_policy=corpus_or_calculator. Il motore "
            "accetta senza citazioni soltanto un numero identico al risultato del tool calculator, "
            "con answer_kind=calculation; le affermazioni documentali restano vincolate alle fonti.",
            "Porta model prevale sul parametro model; strumenti limitati alle connessioni",
            "Fonti e intervalli rimangono legati ai documenti canonici",
            "GraphRAG locale e Agent Graph sono eseguibili dal motore; non richiedono "
            "un router aggiuntivo e non sono tool operativi esterni. Le chiamate modello "
            "rimangono OpenRouter e partecipano al budget.",
            "retrieve BM25 non espone field_weights o boosting per campo; non richiedere "
            "parametri assenti dal catalogo come condizione per accettare un grafo valido.",
            "Confrontare date presenti nei passaggi non implica un filtro temporale obbligatorio. "
            "filters accetta uguaglianze di metadati esistenti, non intervalli inventati.",
            "Una prova ancora da eseguire e una incertezza, non una capability_gap: quel campo "
            "indica soltanto funzioni necessarie che il prodotto non implementa. "
            "Le incertezze vanno in assumptions o tradeoffs; gli esperimenti devono poterle misurare.",
        ],
    }
