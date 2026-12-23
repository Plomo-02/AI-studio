from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from raglab.evaluation import evaluate_retrieval, load_questions
from raglab.graphs import Graph, default_graphs
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.preparation import prepare
from raglab.service import ingest, load_counter, query
from raglab.storage import Store, write_json


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="raglab", description="RAG & Agent Lab — baseline riproducibile")
    cli.add_argument("--workspace", type=Path, default=Path("workspace"))
    cli.add_argument("--tokenizer-dir", type=Path, default=Path(".cache/e5-tokenizer"))
    commands = cli.add_subparsers(dest="command", required=True)
    prepare_cli = commands.add_parser("prepare", help="Scarica corpus FastAPI e tokenizer fissati")
    prepare_cli.add_argument("--corpus", type=Path, default=Path("data/fastapi-pilot"))
    ingest_cli = commands.add_parser("ingest", help="Indicizza Markdown/PDF o un corpus con manifesto")
    ingest_cli.add_argument("path", type=Path)
    ingest_cli.add_argument("--chunk-tokens", type=int, default=384)
    ingest_cli.add_argument("--overlap", type=int, default=48)
    ingest_cli.add_argument(
        "--chunking",
        default="tokens",
        choices=[
            "tokens",
            "characters",
            "sentences",
            "paragraphs",
            "recursive",
            "structure",
            "code",
            "semantic",
            "parent_child",
            "sentence_window",
        ],
    )
    ingest_cli.add_argument("--character-size", type=int, default=1200)
    ingest_cli.add_argument("--parent-tokens", type=int, default=1536)
    ingest_cli.add_argument("--window-sentences", type=int, default=1)
    ingest_cli.add_argument("--semantic-threshold", type=float, default=0.25)
    ingest_cli.add_argument("--semantic-min-tokens", type=int, default=64)
    ingest_cli.add_argument("--semantic-buffer", type=int, default=0)
    ingest_cli.add_argument("--graph", type=Path)
    embed = commands.add_parser("embed", help="Prepara gli embedding dei chunk tramite OpenRouter")
    embed.add_argument("--index")
    embed.add_argument("--plan", action="store_true", help="Mostra budget e cache senza chiamare API")
    for command in ("search", "ask"):
        search_cli = commands.add_parser(
            command,
            help="Recupera evidenze"
            if command == "search"
            else "Recupera evidenze e chiama il generatore reale",
        )
        search_cli.add_argument("question")
        search_cli.add_argument("--index")
        search_cli.add_argument("--top-k", type=int, default=5)
        search_cli.add_argument("--context-tokens", type=int, default=2400)
        search_cli.add_argument("--filter", action="append", default=[], metavar="KEY=VALUE")
        search_cli.add_argument("--graph", type=Path)
        search_cli.add_argument("--mode", choices=["bm25", "dense", "hybrid"], default="bm25")
        search_cli.add_argument("--candidate-k", type=int, default=20)
        search_cli.add_argument("--rrf-k", type=int, default=60)
    evaluate = commands.add_parser("evaluate", help="Valuta solo retrieval; nessuna chiamata LLM")
    evaluate.add_argument("--questions", type=Path, default=Path("data/fastapi-pilot/questions.dev.json"))
    evaluate.add_argument("--index")
    evaluate.add_argument("--split", choices=["dev", "test"], default="dev")
    evaluate.add_argument("--output", type=Path, default=Path("reports/baseline-bm25"))
    evaluate.add_argument("--top-k", type=int, default=5)
    graph_cli = commands.add_parser("graph", help="Esporta o valida grafi JSON")
    graph_commands = graph_cli.add_subparsers(dest="graph_command", required=True)
    export = graph_commands.add_parser("export")
    export.add_argument("directory", type=Path)
    validate = graph_commands.add_parser("validate")
    validate.add_argument("path", type=Path)
    source = commands.add_parser("source", help="Legge una fonte dalla versione usata da una run")
    source.add_argument("run_id")
    source.add_argument("label")
    commands.add_parser("doctor", help="Controlla ambiente e configurazione senza chiamare API")
    serve = commands.add_parser("serve", help="Avvia frontend e API locali")
    serve.add_argument("--port", type=int, default=8000)
    mcp_cli = commands.add_parser("mcp", help="Avvia il server MCP su stdio per coding agent")
    mcp_cli.add_argument(
        "--allow-path",
        action="append",
        default=[],
        type=Path,
        help="Directory aggiuntiva consentita per ingest_sources (ripetibile)",
    )
    mcp_cli.add_argument(
        "--read-only",
        action="store_true",
        help="Disabilita i tool di scrittura (ingest_sources, save_flowgraph)",
    )
    return cli


def read_graph(path: Path | None) -> Graph | None:
    return Graph.model_validate_json(path.read_text(encoding="utf-8")) if path else None


def run(args: argparse.Namespace) -> dict:
    if args.command == "serve":
        import uvicorn

        from raglab.api import create_app

        uvicorn.run(
            create_app(args.workspace, args.tokenizer_dir), host="127.0.0.1", port=args.port, log_level="info"
        )
        return {"status": "stopped"}
    if args.command == "prepare":
        return prepare(args.corpus, args.tokenizer_dir)
    if args.command == "graph":
        if args.graph_command == "validate":
            graph = read_graph(args.path)
            return {"order": graph.validate_graph(), "semantic_hash": graph.semantic_hash()}
        graphs = default_graphs(ChunkConfig(), RetrievalConfig())
        for graph in graphs:
            write_json(args.directory / f"{graph.kind}.json", graph.model_dump(mode="json"))
        return {"exported": [str(args.directory / f"{g.kind}.json") for g in graphs]}
    if args.command == "doctor":
        import os
        import platform
        from importlib.metadata import version

        from raglab.generation import (
            DEFAULT_MODEL,
            OPENROUTER_BASE_URL,
            ConfigurationError,
            LLMConfig,
        )

        has_key = bool(
            os.environ.get("OPENROUTER_API_KEY", "").strip() or os.environ.get("RAG_LLM_API_KEY", "").strip()
        )
        configuration_error = None
        configured = None
        try:
            configured = LLMConfig.from_env()
        except ConfigurationError as error:
            configuration_error = str(error)
        return {
            "python": platform.python_version(),
            "workspace": str(args.workspace.resolve()),
            "tokenizer_available": (args.tokenizer_dir / "tokenizer.json").is_file(),
            "gateway": "openrouter",
            "base_url": OPENROUTER_BASE_URL,
            "model": configured.model
            if configured
            else os.environ.get("RAG_LLM_MODEL", "").strip() or DEFAULT_MODEL,
            "llm_configured": configured is not None,
            "missing_settings": [] if has_key else ["OPENROUTER_API_KEY"],
            "configuration_error": configuration_error,
            "reasoning_enabled": configured.reasoning_enabled if configured else None,
            "dependencies": {k: version(k) for k in ("pydantic", "httpx", "pypdf", "tokenizers")},
        }
    store = Store(args.workspace)
    if args.command == "source":
        report = store.load_run(args.run_id)
        citation = next((c for c in report["context_citations"] if c["label"] == args.label), None)
        if citation is None:
            raise ValueError("Etichetta fonte non presente nella run")
        index = store.load_index(report["index_id"])
        document = next(d for d in index.documents if d.id == citation["source"]["document_id"])
        interval = citation["source"]
        return {"citation": citation, "text": document.text[interval["start"] : interval["end"]]}
    counter = load_counter(args.tokenizer_dir)
    if args.command == "ingest":
        config = ChunkConfig(
            strategy=args.chunking,
            max_tokens=args.chunk_tokens,
            overlap=args.overlap,
            character_size=args.character_size,
            parent_tokens=args.parent_tokens,
            window_sentences=args.window_sentences,
            semantic_threshold=args.semantic_threshold,
            semantic_min_tokens=args.semantic_min_tokens,
            semantic_buffer=args.semantic_buffer,
        )
        index = ingest(args.path, store, counter, config, read_graph(args.graph))
        store.activate_index(index.id)
        return {
            "index_id": index.id,
            "collection_id": index.collection_id,
            "documents": len(index.documents),
            "chunks": len(index.chunks),
            "ingestion_trace": str((store.root / "ingestions" / f"{index.id}.json").resolve()),
        }
    index = store.load_index(args.index)
    if args.command == "embed":
        from raglab.embeddings import EmbeddingConfig, OpenRouterEmbedder, indexing_plan, prepare_vectors

        embedding_config = EmbeddingConfig.from_env()
        if args.plan:
            return {k: v for k, v in indexing_plan(index, store, embedding_config).items() if k != "batches"}
        result = prepare_vectors(index, store, OpenRouterEmbedder(embedding_config))
        return {
            "vector_index_id": result["id"],
            "dimensions": result["dimensions"],
            "chunks": len(result["chunk_ids"]),
            "reused": result["reused"],
        }
    if args.command == "evaluate":
        questions = load_questions(args.questions, index)
        return evaluate_retrieval(
            index, questions, RetrievalConfig(top_k=args.top_k), counter, args.output, args.split
        )
    filters = {}
    for value in args.filter:
        if "=" not in value:
            raise ValueError("I filtri devono avere la forma KEY=VALUE")
        key, item = value.split("=", 1)
        if not key or not item:
            raise ValueError("Chiave e valore del filtro non possono essere vuoti")
        filters[key] = item
    config = RetrievalConfig(
        mode=args.mode,
        top_k=args.top_k,
        context_tokens=args.context_tokens,
        filters=filters,
        candidate_k=args.candidate_k,
        rrf_k=args.rrf_k,
    )
    report = query(
        args.question,
        index,
        store,
        counter,
        config,
        generate=args.command == "ask",
        graph=read_graph(args.graph),
    )
    return {
        "run_id": report["run_id"],
        "status": report["status"],
        "answer": report["answer"],
        "error": report.get("error"),
        "upstream_provider": report.get("upstream_provider"),
        "response_model": report.get("response_model"),
        "usage": report.get("usage"),
        "cost_usd": report.get("cost"),
        "retrieval": report.get("retrieval"),
        "sources": [
            {"label": c["label"], "name": c["name"], "page": c["page"]} for c in report["context_citations"]
        ],
        "report_html": str((store.root / "runs" / f"{report['run_id']}.html").resolve()),
        "report_json": str((store.root / "runs" / f"{report['run_id']}.json").resolve()),
    }


def main(argv: list[str] | None = None) -> int:
    # Carica solo il .env della directory corrente, mai file da directory antenate.
    load_dotenv(Path.cwd() / ".env", override=False)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    if args.command == "mcp":
        from raglab.locks import ResourceLockRegistry
        from raglab.mcp_server import AIStudioMCPServer, resolve_allowed_paths, run_stdio_server

        store = Store(args.workspace)
        locks = ResourceLockRegistry(lock_dir=store.root / ".locks")
        allowed_paths = resolve_allowed_paths(
            args.workspace,
            cli_paths=args.allow_path,
            include_defaults=True,
        )
        server = AIStudioMCPServer(
            store=store,
            locks=locks,
            tokenizer_dir=args.tokenizer_dir,
            allowed_paths=allowed_paths,
            read_only=args.read_only,
        )
        try:
            return run_stdio_server(server)
        except (ValueError, OSError) as error:
            print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
            return 2
    try:
        result = run(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get("status") in {"failed", "blocked_configuration"} else 0
    except (ValueError, OSError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
