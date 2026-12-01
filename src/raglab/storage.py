from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from raglab.models import IndexSnapshot, digest


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


def atomic_write(path: Path, data: bytes) -> None:
    """Write bytes atomically with flush, fsync, and Windows-safe os.replace retries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
        temporary = file.name
    try:
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError as error:
                if os.name != "nt" or getattr(error, "winerror", None) not in {5, 32} or attempt == 5:
                    raise
                time.sleep(0.01 * 2**attempt)
    finally:
        Path(temporary).unlink(missing_ok=True)


def write_json(path: Path, value: Any) -> None:
    atomic_write(path, json_text(value).encode("utf-8"))


def configure_sqlite(connection: sqlite3.Connection) -> sqlite3.Connection:
    """Enable WAL mode, busy_timeout, and foreign_keys on a SQLite connection."""
    connection.execute("PRAGMA busy_timeout=10000")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


class Store:
    def __init__(self, root: Path):
        self.root = root
        self.boot_id: str | None = None
        self.artifacts = root / "artifacts"
        self.artifacts.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS indexes (
                    id TEXT PRIMARY KEY, artifact_hash TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, started_at TEXT NOT NULL,
                    finished_at TEXT, artifact_hash TEXT, boot_id TEXT
                );
                CREATE TABLE IF NOT EXISTS web_run_metadata (
                    run_id TEXT PRIMARY KEY, artifact_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS judgments (
                    run_id TEXT PRIMARY KEY, artifact_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS embedding_cache (
                    cache_key TEXT PRIMARY KEY, artifact_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS vector_indexes (
                    index_id TEXT NOT NULL, config_hash TEXT NOT NULL, artifact_hash TEXT NOT NULL,
                    PRIMARY KEY (index_id, config_hash)
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS graph_versions (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    artifact_hash TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_graphs (
                    id TEXT PRIMARY KEY, index_id TEXT NOT NULL, artifact_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_cache (
                    key TEXT PRIMARY KEY, artifact_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_jobs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, artifact_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, index_id TEXT NOT NULL, title TEXT NOT NULL,
                    config_artifact TEXT NOT NULL, revision INTEGER NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversation_turns (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                    run_id TEXT NOT NULL UNIQUE, artifact_hash TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(conversation_id, sequence)
                );
                CREATE TABLE IF NOT EXISTS memory_summaries (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, policy_hash TEXT NOT NULL,
                    through_sequence INTEGER NOT NULL, artifact_hash TEXT NOT NULL
                );
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(runs)").fetchall()}
            if "boot_id" not in columns:
                db.execute("ALTER TABLE runs ADD COLUMN boot_id TEXT")

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.root / "metadata.sqlite3", timeout=10)
        try:
            configure_sqlite(connection)
            with connection:
                yield connection
        finally:
            connection.close()

    def put_bytes(self, data: bytes) -> str:
        hash_value = digest(data)
        path = self.artifacts / hash_value
        if not path.exists():
            atomic_write(path, data)
        return hash_value

    def read_bytes(self, hash_value: str) -> bytes:
        if len(hash_value) != 64 or any(c not in "0123456789abcdef" for c in hash_value):
            raise ValueError("Hash artefatto non valido")
        raw = (self.artifacts / hash_value).read_bytes()
        if digest(raw) != hash_value:
            raise ValueError("Artefatto corrotto")
        return raw

    def put_json(self, value: Any) -> str:
        return self.put_bytes(json_text(value).encode("utf-8"))

    def get_json(self, hash_value: str):
        return json.loads(self.read_bytes(hash_value))

    def create_conversation(self, index_id, title, config):
        self.load_index(index_id)
        identifier, now = uuid4().hex, datetime.now(UTC).isoformat()
        artifact = self.put_json(config)
        with self.connection() as db:
            db.execute(
                "INSERT INTO conversations VALUES (?,?,?,?,?,?,?)",
                (identifier, index_id, title, artifact, 0, now, now),
            )
        return self.load_conversation(identifier)

    def load_conversation(self, identifier):
        with self.connection() as db:
            row = db.execute(
                "SELECT index_id,title,config_artifact,revision,created_at,updated_at "
                "FROM conversations WHERE id=?",
                (identifier,),
            ).fetchone()
            count = db.execute(
                "SELECT COUNT(*) FROM conversation_turns WHERE conversation_id=?", (identifier,)
            ).fetchone()[0]
        if not row:
            raise ValueError("Conversazione non trovata")
        return {
            "id": identifier,
            "index_id": row[0],
            "title": row[1],
            "config": json.loads(self.read_bytes(row[2])),
            "revision": row[3],
            "created_at": row[4],
            "updated_at": row[5],
            "turns": count,
        }

    def list_conversations(self, index_id):
        with self.connection() as db:
            rows = db.execute(
                "SELECT id FROM conversations WHERE index_id=? ORDER BY updated_at DESC LIMIT 100",
                (index_id,),
            ).fetchall()
        return [self.load_conversation(row[0]) for row in rows]

    def update_conversation(self, identifier, revision, title, config):
        artifact = self.put_json(config)
        with self.connection() as db:
            result = db.execute(
                "UPDATE conversations SET title=?,config_artifact=?,revision=revision+1,"
                "updated_at=? WHERE id=? AND revision=?",
                (title, artifact, datetime.now(UTC).isoformat(), identifier, revision),
            )
            if result.rowcount != 1:
                raise ValueError("La conversazione è cambiata: ricarica prima di salvare")
        return self.load_conversation(identifier)

    def conversation_turns(self, identifier, *, after=0, before=None, limit=200, newest=True):
        with self.connection() as db:
            rows = db.execute(
                "SELECT artifact_hash FROM conversation_turns WHERE conversation_id=? AND sequence>? "
                "AND (? IS NULL OR sequence<=?) ORDER BY sequence "
                + ("DESC" if newest else "ASC")
                + " LIMIT ?",
                (identifier, after, before, before, limit),
            ).fetchall()
        result = [json.loads(self.read_bytes(row[0])) for row in rows]
        return list(reversed(result)) if newest else result

    def append_conversation_turn(self, identifier, revision, report):
        turn = {
            "id": uuid4().hex,
            "conversation_id": identifier,
            "run_id": report["run_id"],
            "sequence": self.load_conversation(identifier)["turns"] + 1,
            "question": report["question"],
            "resolved": (report.get("rewrite") or {}).get("query"),
            "answer": (report.get("answer") or {}).get("text"),
            "clarification": (report.get("rewrite") or {}).get("clarification")
            if report["status"] == "needs_clarification"
            else None,
            "abstained": (report.get("answer") or {}).get("abstained", False),
            "status": report["status"],
            "created_at": datetime.now(UTC).isoformat(),
        }
        artifact = self.put_json(turn)
        with self.connection() as db:
            changed = db.execute(
                "UPDATE conversations SET revision=revision+1,updated_at=? WHERE id=? AND revision=?",
                (turn["created_at"], identifier, revision),
            )
            if changed.rowcount != 1:
                raise ValueError("Conversazione modificata durante la run: turno non aggiunto")
            db.execute(
                "INSERT INTO conversation_turns VALUES (?,?,?,?,?,?)",
                (turn["id"], identifier, turn["sequence"], report["run_id"], artifact, turn["created_at"]),
            )
        return turn

    def memory_summary(self, conversation_id, policy_hash, before):
        with self.connection() as db:
            row = db.execute(
                "SELECT artifact_hash FROM memory_summaries WHERE conversation_id=? AND "
                "policy_hash=? AND through_sequence<=? ORDER BY through_sequence DESC LIMIT 1",
                (conversation_id, policy_hash, before),
            ).fetchone()
        return json.loads(self.read_bytes(row[0])) if row else None

    def save_memory_summary(self, value):
        artifact = self.put_json(value)
        with self.connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO memory_summaries VALUES (?,?,?,?,?)",
                (
                    value["id"],
                    value["conversation_id"],
                    value["policy_hash"],
                    value["through_sequence"],
                    artifact,
                ),
            )

    def save_index(self, index: IndexSnapshot) -> None:
        hash_value = self.put_json(index.model_dump(mode="json"))
        with self.connection() as db:
            existing = db.execute("SELECT artifact_hash FROM indexes WHERE id=?", (index.id,)).fetchone()
            if existing and existing[0] != hash_value:
                previous = IndexSnapshot.model_validate_json(self.read_bytes(existing[0]))
                if previous != index:
                    raise ValueError(
                        "Stesso ID indice con contenuto diverso: aggiornare la versione del componente"
                    )
            db.execute(
                "INSERT OR IGNORE INTO indexes VALUES (?, ?, ?)",
                (index.id, hash_value, datetime.now(UTC).isoformat()),
            )

    def load_index(self, index_id: str | None = None) -> IndexSnapshot:
        with self.connection() as db:
            if index_id:
                row = db.execute("SELECT artifact_hash FROM indexes WHERE id = ?", (index_id,)).fetchone()
            else:
                active = db.execute("SELECT value FROM settings WHERE key='active_index'").fetchone()
                row = (
                    db.execute("SELECT artifact_hash FROM indexes WHERE id=?", (active[0],)).fetchone()
                    if active
                    else db.execute(
                        "SELECT artifact_hash FROM indexes ORDER BY created_at DESC LIMIT 1"
                    ).fetchone()
                )
        if row is None:
            raise ValueError("Indice non trovato: eseguire raglab ingest")
        return IndexSnapshot.model_validate_json(self.read_bytes(row[0]))

    def activate_index(self, index_id: str) -> None:
        self.load_index(index_id)
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('active_index',?)", (index_id,))

    def list_indexes(self) -> list[dict]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,artifact_hash,created_at FROM indexes ORDER BY created_at DESC"
            ).fetchall()
        result = []
        for index_id, artifact, created_at in rows:
            index = IndexSnapshot.model_validate_json(self.read_bytes(artifact))
            if index.implementation == "composite-runtime-v1":
                continue
            result.append(
                {
                    "id": index_id,
                    "created_at": created_at,
                    "collection_id": index.collection_id,
                    "documents": len(index.documents),
                    "chunks": len(index.chunks),
                    "config": index.chunk_config.model_dump(mode="json"),
                }
            )
        return result

    def start_run(self, boot_id: str | None = None) -> str:
        run_id = uuid4().hex
        from raglab.progress import emit

        emit("run_started", run_id=run_id)
        effective_boot_id = boot_id if boot_id is not None else self.boot_id
        with self.connection() as db:
            db.execute(
                "INSERT INTO runs (id,status,started_at,boot_id) VALUES (?,?,?,?)",
                (run_id, "running", datetime.now(UTC).isoformat(), effective_boot_id),
            )
        return run_id

    def reconcile_runs(self, current_boot_id: str) -> None:
        """Mark stale `running` runs from previous boots as `interrupted`."""
        with self.connection() as db:
            db.execute(
                "UPDATE runs SET status='interrupted', finished_at=? "
                "WHERE status='running' AND (boot_id IS NULL OR boot_id != ?)",
                (datetime.now(UTC).isoformat(), current_boot_id),
            )

    def save_knowledge_graph(self, graph):
        artifact = self.put_json(graph.model_dump(mode="json"))
        with self.connection() as db:
            old = db.execute("SELECT artifact_hash FROM knowledge_graphs WHERE id=?", (graph.id,)).fetchone()
            if old and old[0] != artifact:
                raise ValueError("Versione GraphRAG immutabile: contenuto diverso con lo stesso ID")
            db.execute(
                "INSERT OR IGNORE INTO knowledge_graphs VALUES (?,?,?,?)",
                (graph.id, graph.index_id, artifact, datetime.now(UTC).isoformat()),
            )

    def load_knowledge_graph(self, graph_id=None, *, index_id=None):
        from raglab.knowledge.models import KnowledgeGraph

        with self.connection() as db:
            if not graph_id:
                row = db.execute(
                    "SELECT value FROM settings WHERE key=?", (f"knowledge:{index_id}",)
                ).fetchone()
                graph_id = row[0] if row else None
            row = db.execute("SELECT artifact_hash FROM knowledge_graphs WHERE id=?", (graph_id,)).fetchone()
        if not row:
            raise ValueError("Grafo GraphRAG non pronto: crealo nella scheda GraphRAG")
        graph = KnowledgeGraph.model_validate_json(self.read_bytes(row[0]))
        if index_id and graph.index_id != index_id:
            raise ValueError("Il grafo GraphRAG appartiene a una diversa versione del chunking")
        return graph

    def activate_knowledge_graph(self, graph_id):
        graph = self.load_knowledge_graph(graph_id)
        with self.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES (?,?)", (f"knowledge:{graph.index_id}", graph_id)
            )

    def list_knowledge_graphs(self, index_id=None):
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,created_at FROM knowledge_graphs WHERE (? IS NULL OR index_id=?) "
                "ORDER BY created_at DESC",
                (index_id, index_id),
            ).fetchall()
        result = []
        for identifier, created in rows:
            graph = self.load_knowledge_graph(identifier)
            result.append(
                {
                    "id": graph.id,
                    "index_id": graph.index_id,
                    "created_at": created,
                    "method": graph.config.method,
                    "nodes": len(graph.nodes),
                    "edges": len(graph.edges),
                    "communities": len(graph.communities),
                    "chunks": len(graph.chunk_ids),
                    "config": graph.config.model_dump(mode="json"),
                }
            )
        return result

    def get_knowledge_cache(self, key):
        with self.connection() as db:
            row = db.execute("SELECT artifact_hash FROM knowledge_cache WHERE key=?", (key,)).fetchone()
        return {"artifact_hash": row[0], "value": json.loads(self.read_bytes(row[0]))} if row else None

    def cache_knowledge(self, key, value):
        artifact = self.put_json(value)
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO knowledge_cache VALUES (?,?)", (key, artifact))
        return self.get_knowledge_cache(key)

    def save_knowledge_job(self, report):
        artifact = self.put_json(report)
        with self.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO knowledge_jobs VALUES (?,?,?)",
                (report["job_id"], report["status"], artifact),
            )
        write_json(self.root / "knowledge-jobs" / f"{report['job_id']}.json", report)

    def load_knowledge_job(self, job_id):
        with self.connection() as db:
            row = db.execute("SELECT artifact_hash FROM knowledge_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise ValueError("Preparazione GraphRAG non trovata")
        return json.loads(self.read_bytes(row[0]))

    def cancel_knowledge_job(self, job_id):
        # Flag separato: l'aggiornamento del progresso non può cancellare la richiesta di stop.
        self.load_knowledge_job(job_id)
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (f"knowledge-cancel:{job_id}", "1"))

    def knowledge_cancelled(self, job_id):
        with self.connection() as db:
            return bool(
                db.execute(
                    "SELECT value FROM settings WHERE key=?", (f"knowledge-cancel:{job_id}",)
                ).fetchone()
            )

    def save_graph(self, name: str, graph: dict) -> dict:
        identifier = digest({"name": name, "graph": graph})
        artifact = self.put_json(graph)
        created = datetime.now(UTC).isoformat()
        with self.connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO graph_versions VALUES (?,?,?,?)", (identifier, name, artifact, created)
            )
        return {"id": identifier, "name": name, "graph": graph}

    def list_graphs(self) -> list[dict]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,name,created_at FROM graph_versions ORDER BY created_at DESC LIMIT 50"
            ).fetchall()
        return [{"id": identifier, "name": name, "created_at": created} for identifier, name, created in rows]

    def load_graph(self, identifier: str) -> dict:
        with self.connection() as db:
            row = db.execute(
                "SELECT name,artifact_hash FROM graph_versions WHERE id=?", (identifier,)
            ).fetchone()
        if not row:
            raise ValueError("Versione del grafo non trovata")
        return {"id": identifier, "name": row[0], "graph": json.loads(self.read_bytes(row[1]))}

    def finish_run(self, run_id: str, status: str, report: dict) -> dict:
        report = {**report, "run_id": run_id, "status": status}
        from raglab.progress import current

        if current.get() is not None:
            report["execution_id"] = current.get()["id"]
        if report.get("graph", {}).get("kind") == "query":
            from raglab.engine import flow_summary
            from raglab.graphs import Graph

            report["flow"] = flow_summary(Graph.model_validate(report["graph"]), report.get("trace", []))
        hash_value = self.put_json(report)
        with self.connection() as db:
            db.execute(
                "UPDATE runs SET status=?,finished_at=?,artifact_hash=? WHERE id=?",
                (status, datetime.now(UTC).isoformat(), hash_value, run_id),
            )
        write_json(self.root / "runs" / f"{run_id}.json", report)
        return report

    def load_run(self, run_id: str) -> dict:
        with self.connection() as db:
            row = db.execute("SELECT artifact_hash FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None or row[0] is None:
            raise ValueError("Run non trovata o non terminata")
        return json.loads(self.read_bytes(row[0]))

    def recent_runs(self, limit: int = 20) -> list[dict]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,status,started_at,artifact_hash FROM runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result = []
        for run_id, status, started_at, artifact in rows:
            report = json.loads(self.read_bytes(artifact)) if artifact else {}
            result.append(
                {
                    "id": run_id,
                    "status": status,
                    "started_at": started_at,
                    "question": report.get("question", "Esecuzione interrotta"),
                }
            )
        return result

    def save_web_metadata(self, run_id: str, data: dict) -> None:
        artifact = self.put_json(data)
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO web_run_metadata VALUES (?,?)", (run_id, artifact))

    def load_web_metadata(self, run_id: str) -> dict:
        with self.connection() as db:
            row = db.execute(
                "SELECT artifact_hash FROM web_run_metadata WHERE run_id=?", (run_id,)
            ).fetchone()
        return json.loads(self.read_bytes(row[0])) if row else {}

    def save_judgment(self, run_id: str, result: dict) -> None:
        artifact = self.put_json(result)
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO judgments VALUES (?,?)", (run_id, artifact))

    def load_judgment(self, run_id: str) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT artifact_hash FROM judgments WHERE run_id=?", (run_id,)).fetchone()
        return json.loads(self.read_bytes(row[0])) if row else None

    def get_embedding(self, cache_key: str) -> dict | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT artifact_hash FROM embedding_cache WHERE cache_key=?", (cache_key,)
            ).fetchone()
        return json.loads(self.read_bytes(row[0])) if row else None

    def cache_embedding(self, cache_key: str, data: dict) -> None:
        artifact = self.put_json(data)
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO embedding_cache VALUES (?,?)", (cache_key, artifact))

    def load_vector_index(self, index_id: str, config_hash: str) -> dict | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT artifact_hash FROM vector_indexes WHERE index_id=? AND config_hash=?",
                (index_id, config_hash),
            ).fetchone()
        return json.loads(self.read_bytes(row[0])) if row else None

    def save_vector_index(self, index_id: str, config_hash: str, data: dict) -> None:
        artifact = self.put_json(data)
        with self.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO vector_indexes VALUES (?,?,?)", (index_id, config_hash, artifact)
            )
