from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from raglab.i18n import tr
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


def _run_references_index(report: dict, index_id: str) -> bool:
    """Return True if a run report references `index_id` directly or through nodes/plans."""
    if report.get("index_id") == index_id:
        return True
    if index_id in (report.get("source_index_ids") or ()):
        return True
    plan = report.get("execution_plan") or {}
    if plan.get("index_id") == index_id or index_id in (plan.get("index_refs") or {}).values():
        return True
    for node in (report.get("graph") or {}).get("nodes") or ():
        if (node.get("parameters") or {}).get("index_id") == index_id:
            return True
    for event in report.get("trace") or ():
        if (event.get("diagnostics") or {}).get("index_id") == index_id:
            return True
    return False


def _run_references_knowledge_graph(report: dict, graph_id: str) -> bool:
    """Return True if a run report references GraphRAG `graph_id`."""
    if report.get("knowledge_graph_id") == graph_id or report.get("graph_id") == graph_id:
        return True
    retrieval = report.get("retrieval") or {}
    if retrieval.get("knowledge_graph_id") == graph_id:
        return True
    if (retrieval.get("graph") or {}).get("knowledge_graph_id") == graph_id:
        return True
    if any(gs.get("knowledge_graph_id") == graph_id for gs in (retrieval.get("graph_searches") or ())):
        return True
    if (report.get("agent_decision") or {}).get("knowledge_graph_id") == graph_id:
        return True
    plan = report.get("execution_plan") or {}
    if plan.get("knowledge_graph_id") == graph_id or graph_id in (
        plan.get("knowledge_graphs") or {}
    ).values():
        return True
    for node in (report.get("graph") or {}).get("nodes") or ():
        if (node.get("parameters") or {}).get("knowledge_graph_id") == graph_id:
            return True
    for event in report.get("trace") or ():
        if (event.get("diagnostics") or {}).get("knowledge_graph_id") == graph_id:
            return True
    return False


class ResourceNotFoundError(ValueError):
    """Raised when a requested persisted resource does not exist."""


class ResourceConflictError(ValueError):
    """Raised when a resource cannot be deleted or mutated due to provenance or active state."""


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
                CREATE TABLE IF NOT EXISTS node_definitions (
                    id TEXT PRIMARY KEY, definition_id TEXT NOT NULL, name TEXT NOT NULL,
                    node_type TEXT NOT NULL, artifact_hash TEXT NOT NULL, created_at TEXT NOT NULL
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
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    sequence INTEGER NOT NULL,
                    run_id TEXT NOT NULL UNIQUE, artifact_hash TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(conversation_id, sequence)
                );
                CREATE TABLE IF NOT EXISTS memory_summaries (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    policy_hash TEXT NOT NULL,
                    through_sequence INTEGER NOT NULL, artifact_hash TEXT NOT NULL
                );
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(runs)").fetchall()}
            if "boot_id" not in columns:
                db.execute("ALTER TABLE runs ADD COLUMN boot_id TEXT")
            node_columns = {
                row[1] for row in db.execute("PRAGMA table_info(node_definitions)").fetchall()
            }
            if "definition_id" not in node_columns:
                db.execute("ALTER TABLE node_definitions ADD COLUMN definition_id TEXT")
                db.execute("UPDATE node_definitions SET definition_id=id WHERE definition_id IS NULL")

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
            raise ValueError(tr("Hash artefatto non valido", "Invalid artifact hash"))
        raw = (self.artifacts / hash_value).read_bytes()
        if digest(raw) != hash_value:
            raise ValueError(tr("Artefatto corrotto", "Corrupted artifact"))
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
            raise ValueError(tr("Conversazione non trovata", "Conversation not found"))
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
                raise ValueError(
                    tr(
                        "La conversazione è cambiata: ricarica prima di salvare",
                        "Conversation has changed: reload before saving",
                    )
                )
        return self.load_conversation(identifier)

    def delete_conversation(self, identifier: str) -> None:
        with self.connection() as db:
            db.execute("DELETE FROM memory_summaries WHERE conversation_id=?", (identifier,))
            db.execute("DELETE FROM conversation_turns WHERE conversation_id=?", (identifier,))
            result = db.execute("DELETE FROM conversations WHERE id=?", (identifier,))
            if result.rowcount != 1:
                raise ResourceNotFoundError(tr("Conversazione non trovata", "Conversation not found"))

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
                raise ValueError(
                    tr(
                        "Conversazione modificata durante la run: turno non aggiunto",
                        "Conversation changed during the run: turn not appended",
                    )
                )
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
                        tr(
                            "Stesso ID indice con contenuto diverso: aggiornare la versione del componente",
                            "Same index ID with different content: bump the component version",
                        )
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
                if active:
                    row = db.execute("SELECT artifact_hash FROM indexes WHERE id=?", (active[0],)).fetchone()
                else:
                    row = None
                    fallback_rows = db.execute(
                        "SELECT artifact_hash FROM indexes ORDER BY created_at DESC"
                    ).fetchall()
                    for candidate in fallback_rows:
                        snap = IndexSnapshot.model_validate_json(self.read_bytes(candidate[0]))
                        if snap.implementation != "composite-runtime-v1":
                            row = candidate
                            break
        if row is None:
            raise ValueError(
                tr(
                    "Indice non trovato: eseguire raglab ingest",
                    "Index not found: upload and index documents first",
                )
            )
        return IndexSnapshot.model_validate_json(self.read_bytes(row[0]))

    def activate_index(self, index_id: str) -> None:
        self.load_index(index_id)
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('active_index',?)", (index_id,))

    def active_index_id(self) -> str | None:
        """Return the currently active index ID, falling back to the latest saved index."""
        with self.connection() as db:
            active = db.execute("SELECT value FROM settings WHERE key='active_index'").fetchone()
            if active:
                return active[0]
            rows = db.execute("SELECT id, artifact_hash FROM indexes ORDER BY created_at DESC").fetchall()
        for idx_id, artifact in rows:
            snapshot = IndexSnapshot.model_validate_json(self.read_bytes(artifact))
            if snapshot.implementation != "composite-runtime-v1":
                return idx_id
        return rows[0][0] if rows else None

    def delete_index(self, index_id: str, *, force: bool = False) -> None:
        """Delete an index; reject 409 if active, linked, or used in runs unless force=True."""
        with self.connection() as db:
            row = db.execute("SELECT artifact_hash FROM indexes WHERE id=?", (index_id,)).fetchone()
            if row is None:
                raise ResourceNotFoundError(tr("Indice non trovato", "Index not found"))
            if not force:
                if self.active_index_id() == index_id:
                    raise ResourceConflictError(
                        tr(
                            "Impossibile eliminare l'indice attivo: attiva un'altra versione prima di "
                            "eliminarlo per preservare la provenienza.",
                            "Cannot delete the active index: activate another version first "
                            "to preserve provenance.",
                        )
                    )
                if db.execute(
                    "SELECT 1 FROM knowledge_graphs WHERE index_id=? LIMIT 1", (index_id,)
                ).fetchone():
                    raise ResourceConflictError(
                        tr(
                            "Impossibile eliminare l'indice: è utilizzato da un grafo GraphRAG. "
                            "Conservato per preservare la provenienza.",
                            "Cannot delete index: it is used by a GraphRAG graph "
                            "and kept to preserve provenance.",
                        )
                    )
                if db.execute(
                    "SELECT 1 FROM conversations WHERE index_id=? LIMIT 1", (index_id,)
                ).fetchone():
                    raise ResourceConflictError(
                        tr(
                            "Impossibile eliminare l'indice: è utilizzato da una o più conversazioni. "
                            "Elimina prima le conversazioni collegate per preservare la provenienza.",
                            "Cannot delete index: it is used by one or more conversations. "
                            "Delete linked conversations first to preserve provenance.",
                        )
                    )
            run_rows = db.execute("SELECT status, artifact_hash FROM runs").fetchall()
        for status, artifact_hash in run_rows:
            if status == "running":
                raise ResourceConflictError(
                    tr(
                        "Impossibile eliminare l'indice mentre è presente una run in esecuzione.",
                        "Cannot delete index while a run is in progress.",
                    )
                )
            if (
                not force
                and artifact_hash
                and _run_references_index(json.loads(self.read_bytes(artifact_hash)), index_id)
            ):
                raise ResourceConflictError(
                    tr(
                        "Impossibile eliminare l'indice: è referenziato da una o più run storiche "
                        "e va conservato per la provenienza delle citazioni.",
                        "Cannot delete index: it is referenced by historical runs "
                        "and kept for citation provenance.",
                    )
                )
        with self.connection() as db:
            db.execute(
                "DELETE FROM settings WHERE key='active_index' AND value=?",
                (index_id,),
            )
            if force:
                db.execute(
                    "DELETE FROM settings WHERE key=?",
                    (f"knowledge:{index_id}",),
                )
            db.execute("DELETE FROM vector_indexes WHERE index_id=?", (index_id,))
            result = db.execute("DELETE FROM indexes WHERE id=?", (index_id,))
            if result.rowcount != 1:
                raise ResourceNotFoundError(tr("Indice non trovato", "Index not found"))
        names = self.load_index_names()
        if index_id in names:
            names.pop(index_id, None)
            write_json(self.root / "index-names.json", names)

    def load_index_names(self) -> dict[str, str]:
        """Load custom human-friendly index names keyed by index_id."""
        path = self.root / "index-names.json"
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(k): str(v).strip()
            for k, v in raw.items()
            if isinstance(k, str) and isinstance(v, str) and v.strip()
        }

    def get_index_name(self, index_id: str) -> str:
        """Return custom name for an index_id or empty string if unnamed."""
        return self.load_index_names().get(index_id, "")

    def set_index_name(self, index_id: str, name: str) -> str:
        """Assign or clear a human-friendly name for an existing index."""
        self.load_index(index_id)
        cleaned = name.strip()
        names = self.load_index_names()
        if cleaned:
            names[index_id] = cleaned
        else:
            names.pop(index_id, None)
        write_json(self.root / "index-names.json", names)
        return cleaned

    def list_indexes(self) -> list[dict]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,artifact_hash,created_at FROM indexes ORDER BY created_at DESC"
            ).fetchall()
        names = self.load_index_names()
        result = []
        for index_id, artifact, created_at in rows:
            index = IndexSnapshot.model_validate_json(self.read_bytes(artifact))
            if index.implementation == "composite-runtime-v1":
                continue
            result.append(
                {
                    "id": index_id,
                    "name": names.get(index_id, ""),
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
                raise ValueError(
                    tr(
                        "Versione GraphRAG immutabile: contenuto diverso con lo stesso ID",
                        "Immutable GraphRAG version: different content with the same ID",
                    )
                )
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
            raise ValueError(
                tr(
                    "Grafo GraphRAG non pronto: crealo nella scheda GraphRAG",
                    "GraphRAG graph not ready: build it in the Knowledge tab",
                )
            )
        graph = KnowledgeGraph.model_validate_json(self.read_bytes(row[0]))
        if index_id and graph.index_id != index_id:
            raise ValueError(
                tr(
                    "Il grafo GraphRAG appartiene a una diversa versione del chunking",
                    "GraphRAG graph belongs to a different chunking version",
                )
            )
        return graph

    def activate_knowledge_graph(self, graph_id):
        graph = self.load_knowledge_graph(graph_id)
        with self.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES (?,?)", (f"knowledge:{graph.index_id}", graph_id)
            )

    def delete_knowledge_graph(self, graph_id: str) -> None:
        """Delete an unused, non-active GraphRAG graph; reject if active or referenced by any run."""
        with self.connection() as db:
            row = db.execute("SELECT index_id FROM knowledge_graphs WHERE id=?", (graph_id,)).fetchone()
            if row is None:
                raise ResourceNotFoundError(tr("Grafo GraphRAG non trovato", "GraphRAG graph not found"))
            kg_index_id = row[0]
            active = db.execute(
                "SELECT value FROM settings WHERE key=?", (f"knowledge:{kg_index_id}",)
            ).fetchone()
            if active and active[0] == graph_id:
                raise ResourceConflictError(
                    tr(
                        "Impossibile eliminare il grafo GraphRAG attivo: attiva un altro grafo prima "
                        "di eliminarlo per preservare la provenienza.",
                        "Cannot delete the active GraphRAG graph: activate another graph first "
                        "to preserve provenance.",
                    )
                )
            run_rows = db.execute("SELECT status, artifact_hash FROM runs").fetchall()
        for status, artifact_hash in run_rows:
            if status == "running":
                raise ResourceConflictError(
                    tr(
                        "Impossibile eliminare il grafo GraphRAG mentre è presente una run in esecuzione.",
                        "Cannot delete GraphRAG graph while a run is in progress.",
                    )
                )
            if artifact_hash and _run_references_knowledge_graph(
                json.loads(self.read_bytes(artifact_hash)), graph_id
            ):
                raise ResourceConflictError(
                    tr(
                        "Impossibile eliminare il grafo GraphRAG: è referenziato da una o più run storiche "
                        "e va conservato per la provenienza delle citazioni.",
                        "Cannot delete GraphRAG graph: it is referenced by historical runs "
                        "and kept for citation provenance.",
                    )
                )
        with self.connection() as db:
            db.execute("DELETE FROM vector_indexes WHERE index_id=?", (graph_id,))
            result = db.execute("DELETE FROM knowledge_graphs WHERE id=?", (graph_id,))
            if result.rowcount != 1:
                raise ResourceNotFoundError(tr("Grafo GraphRAG non trovato", "GraphRAG graph not found"))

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
            raise ValueError(tr("Preparazione GraphRAG non trovata", "GraphRAG build job not found"))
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
            row = db.execute("SELECT created_at FROM graph_versions WHERE id=?", (identifier,)).fetchone()
        return {"id": identifier, "name": name, "created_at": row[0] if row else created, "graph": graph}

    def list_graphs(self) -> list[dict]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,name,created_at FROM graph_versions ORDER BY created_at DESC LIMIT 50"
            ).fetchall()
        return [{"id": identifier, "name": name, "created_at": created} for identifier, name, created in rows]

    def load_graph(self, identifier: str) -> dict:
        with self.connection() as db:
            row = db.execute(
                "SELECT name,artifact_hash,created_at FROM graph_versions WHERE id=?", (identifier,)
            ).fetchone()
        if not row:
            raise ResourceNotFoundError(tr("Versione del grafo non trovata", "Graph version not found"))
        return {
            "id": identifier,
            "name": row[0],
            "created_at": row[2],
            "graph": json.loads(self.read_bytes(row[1])),
        }

    def rename_graph(self, identifier: str, name: str) -> dict:
        clean = name.strip()
        if not clean:
            raise ValueError(tr("Inserisci un nome valido per la pipeline", "Enter a valid pipeline name"))
        with self.connection() as db:
            result = db.execute("UPDATE graph_versions SET name=? WHERE id=?", (clean, identifier))
            if result.rowcount != 1:
                raise ResourceNotFoundError(tr("Versione del grafo non trovata", "Graph version not found"))
            row = db.execute("SELECT created_at FROM graph_versions WHERE id=?", (identifier,)).fetchone()
        return {"id": identifier, "name": clean, "created_at": row[0]}

    def delete_graph(self, identifier: str) -> None:
        with self.connection() as db:
            result = db.execute("DELETE FROM graph_versions WHERE id=?", (identifier,))
            if result.rowcount != 1:
                raise ResourceNotFoundError(tr("Versione del grafo non trovata", "Graph version not found"))

    def save_node_definition(
        self, name: str, node_type: str, parameters: dict, *, definition_id: str | None = None
    ) -> dict:
        """Create a definition or append an immutable revision to an existing definition."""
        clean_name = name.strip()
        clean_type = node_type.strip()
        if not clean_name or not clean_type or not isinstance(parameters, dict):
            raise ValueError(
                tr(
                    "Nome, tipo e parametri del nodo sono obbligatori",
                    "Node name, type, and parameters are required",
                )
            )
        existing_definition_id = definition_id
        definition_id = definition_id or uuid4().hex
        if existing_definition_id:
            with self.connection() as db:
                row = db.execute(
                    "SELECT node_type FROM node_definitions WHERE definition_id=? LIMIT 1",
                    (definition_id,),
                ).fetchone()
            if not row:
                raise ResourceNotFoundError(tr("Definizione nodo non trovata", "Node definition not found"))
            if row[0] != clean_type:
                raise ValueError(
                    tr(
                        "Il tipo del nodo non può cambiare tra le revisioni",
                        "Node type cannot change across revisions",
                    )
                )
        definition = {"node_type": clean_type, "parameters": parameters}
        created = datetime.now(UTC).isoformat()
        identifier = digest(
            {"definition_id": definition_id, "name": clean_name, **definition, "created_at": created}
        )
        artifact = self.put_json(definition)
        with self.connection() as db:
            db.execute(
                "INSERT INTO node_definitions "
                "(id,definition_id,name,node_type,artifact_hash,created_at) VALUES (?,?,?,?,?,?)",
                (identifier, definition_id, clean_name, clean_type, artifact, created),
            )
        return {
            "id": identifier,
            "definition_id": definition_id,
            "name": clean_name,
            **definition,
            "created_at": created,
        }

    def list_node_definitions(self, search: str = "") -> list[dict]:
        """List saved definitions, optionally matching their name or node type."""
        term = f"%{search.strip().casefold()}%"
        with self.connection() as db:
            rows = db.execute(
                "SELECT d.id,d.definition_id,d.name,d.node_type,d.created_at FROM node_definitions d "
                "WHERE (lower(d.name) LIKE ? OR lower(d.node_type) LIKE ?) AND d.id=("
                "SELECT latest.id FROM node_definitions latest "
                "WHERE latest.definition_id=d.definition_id "
                "ORDER BY latest.created_at DESC,latest.id DESC LIMIT 1) "
                "ORDER BY d.created_at DESC,d.id DESC,d.name",
                (term, term),
            ).fetchall()
        return [
            {
                "id": identifier,
                "definition_id": definition_id,
                "name": name,
                "node_type": node_type,
                "created_at": created,
            }
            for identifier, definition_id, name, node_type, created in rows
        ]

    def list_node_revisions(self, definition_id: str) -> list[dict]:
        """List immutable revisions in one saved node definition lineage."""
        with self.connection() as db:
            rows = db.execute(
                "SELECT id,definition_id,name,node_type,created_at FROM node_definitions "
                "WHERE definition_id=? ORDER BY created_at DESC,id DESC",
                (definition_id,),
            ).fetchall()
        if not rows:
            raise ResourceNotFoundError(tr("Definizione nodo non trovata", "Node definition not found"))
        return [
            {
                "id": identifier,
                "definition_id": lineage,
                "name": name,
                "node_type": node_type,
                "created_at": created,
            }
            for identifier, lineage, name, node_type, created in rows
        ]

    def load_node_definition(self, identifier: str) -> dict:
        """Load one immutable node definition revision."""
        with self.connection() as db:
            row = db.execute(
                "SELECT definition_id,name,node_type,artifact_hash,created_at "
                "FROM node_definitions WHERE id=?",
                (identifier,),
            ).fetchone()
        if not row:
            raise ResourceNotFoundError(tr("Definizione nodo non trovata", "Node definition not found"))
        definition = self.get_json(row[3])
        return {"id": identifier, "definition_id": row[0], "name": row[1], **definition, "created_at": row[4]}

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
            raise ValueError(tr("Run non trovata o non terminata", "Run not found or not finished"))
        return json.loads(self.read_bytes(row[0]))

    def delete_run(self, run_id: str) -> None:
        with self.connection() as db:
            row = db.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise ResourceNotFoundError(tr("Run non trovata", "Run not found"))
            if row[0] == "running":
                raise ResourceConflictError(
                    tr(
                        "Impossibile eliminare una run attualmente in esecuzione",
                        "Cannot delete a run that is currently running",
                    )
                )
            db.execute("DELETE FROM judgments WHERE run_id=?", (run_id,))
            db.execute("DELETE FROM web_run_metadata WHERE run_id=?", (run_id,))
            db.execute("DELETE FROM runs WHERE id=?", (run_id,))
        (self.root / "runs" / f"{run_id}.json").unlink(missing_ok=True)
        (self.root / "runs" / f"{run_id}.html").unlink(missing_ok=True)
        shutil.rmtree(self.root / "runs" / run_id, ignore_errors=True)

    def _load_json_dict(self, artifact_hash: str | None) -> dict[str, Any]:
        if not artifact_hash:
            return {}
        try:
            loaded = json.loads(self.read_bytes(artifact_hash))
            return loaded if isinstance(loaded, dict) else {}
        except (ValueError, KeyError, OSError, TypeError):
            return {}

    @staticmethod
    def _extract_run_model(report: dict[str, Any], pipeline: dict[str, Any]) -> str | None:
        generator_config = report.get("generator_config")
        direct = report.get("response_model") or (
            generator_config.get("model") if isinstance(generator_config, dict) else None
        )
        if isinstance(direct, str) and direct:
            return direct
        calls = pipeline.get("calls")
        if not isinstance(calls, list):
            return None
        for call in calls:
            if not isinstance(call, dict) or call.get("kind") == "embedding":
                continue
            config = call.get("configuration") if isinstance(call.get("configuration"), dict) else {}
            candidate = call.get("response_model") or call.get("model") or config.get("model")
            if isinstance(candidate, str) and candidate:
                return candidate
        return None

    @staticmethod
    def _extract_duration_ms(
        metrics: dict[str, Any],
        report: dict[str, Any],
        started_at: str | None,
        finished_at: str | None,
    ) -> float | None:
        for value in (metrics.get("total_ms"), metrics.get("duration_ms"), report.get("duration_ms")):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        if started_at and finished_at:
            try:
                delta = datetime.fromisoformat(finished_at) - datetime.fromisoformat(started_at)
                return max(0.0, delta.total_seconds() * 1000.0)
            except ValueError:
                return None
        return None

    def recent_runs(self, limit: int = 50) -> list[dict]:
        """Return recent run summaries with safe fallbacks for partial or interrupted runs."""
        with self.connection() as db:
            rows = db.execute(
                "SELECT r.id, r.status, r.started_at, r.finished_at, r.artifact_hash, w.artifact_hash "
                "FROM runs r "
                "LEFT JOIN web_run_metadata w ON w.run_id = r.id "
                "ORDER BY r.started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result = []
        for run_id, status, started_at, finished_at, artifact, web_artifact in rows:
            report = self._load_json_dict(artifact)
            web_meta = self._load_json_dict(web_artifact)
            metrics = web_meta.get("metrics") if isinstance(web_meta.get("metrics"), dict) else {}
            if not metrics and isinstance(report.get("metrics"), dict):
                metrics = report["metrics"]
            pipeline = report.get("pipeline") if isinstance(report.get("pipeline"), dict) else {}
            retrieval = report.get("retrieval") if isinstance(report.get("retrieval"), dict) else {}

            raw_question = report.get("question")
            question = (
                raw_question
                if isinstance(raw_question, str) and raw_question.strip()
                else tr("Esecuzione interrotta", "Interrupted run")
            )

            if "query_cost_usd" in metrics:
                cost_reported_usd = metrics.get("query_cost_usd")
            elif "cost_reported_usd" in pipeline:
                cost_reported_usd = pipeline.get("cost_reported_usd")
            else:
                cost_reported_usd = report.get("cost")

            if "cost_partial" in metrics:
                cost_partial = bool(metrics.get("cost_partial"))
            elif "cost_partial" in pipeline:
                cost_partial = bool(pipeline.get("cost_partial"))
            else:
                cost_partial = False

            cost_source = (
                metrics.get("cost_source")
                or pipeline.get("cost_source")
                or report.get("cost_source")
            )

            mode = (
                report.get("mode")
                or retrieval.get("mode")
                or (
                    "flowgraph"
                    if report.get("pipeline_implementation") == "composable-v2" or report.get("graph")
                    else None
                )
            )
            generation_enabled = (
                report.get("generation_enabled")
                if isinstance(report.get("generation_enabled"), bool)
                else None
            )
            node_revisions = [
                {
                    key: revision[key]
                    for key in (
                        "node_path",
                        "node_id",
                        "node_type",
                        "definition_id",
                        "revision_id",
                        "name",
                        "config_hash",
                    )
                    if key in revision
                }
                for revision in report.get("node_revisions", [])
                if isinstance(revision, dict)
            ]
            workspace_dependencies = [
                {
                    key: dependency[key]
                    for key in ("node_path", "kind", "resource_id", "name", "config_hash")
                    if key in dependency
                }
                for dependency in report.get("workspace_dependencies", [])
                if isinstance(dependency, dict)
            ]
            result.append(
                {
                    "id": run_id,
                    "status": status,
                    "started_at": started_at,
                    "question": question,
                    "model": self._extract_run_model(report, pipeline),
                    "duration_ms": self._extract_duration_ms(metrics, report, started_at, finished_at),
                    "cost_reported_usd": cost_reported_usd,
                    "cost_partial": cost_partial,
                    "cost_source": cost_source,
                    "index_id": report.get("index_id"),
                    "graph_hash": report.get("graph_hash"),
                    "effective_graph_hash": report.get("effective_graph_hash"),
                    "node_revisions": node_revisions,
                    "workspace_dependencies": workspace_dependencies,
                    "mode": mode,
                    "generation_enabled": generation_enabled,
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

    def find_any_vector_index(self, index_id: str) -> dict | None:
        """Return any stored vector index descriptor for the given index or KG id."""
        with self.connection() as db:
            row = db.execute(
                "SELECT artifact_hash FROM vector_indexes WHERE index_id=? LIMIT 1",
                (index_id,),
            ).fetchone()
        return self.get_json(row[0]) if row is not None else None

    def save_vector_index(self, index_id: str, config_hash: str, data: dict) -> None:
        artifact = self.put_json(data)
        with self.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO vector_indexes VALUES (?,?,?)", (index_id, config_hash, artifact)
            )

    def load_parsing_defaults(self):
        """Load workspace parsing defaults, returning safe defaults when absent or corrupt."""
        from pydantic import ValidationError

        from raglab.pdf_models import ParsingDefaults

        path = self.root / "parsing-defaults.json"
        if not path.is_file():
            return ParsingDefaults()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return ParsingDefaults.model_validate(raw)
        except (OSError, ValueError, ValidationError):
            return ParsingDefaults()

    def save_parsing_defaults(self, defaults):
        """Validate and atomically persist workspace parsing defaults."""
        from raglab.pdf_models import ParsingDefaults

        validated = (
            defaults
            if isinstance(defaults, ParsingDefaults)
            else ParsingDefaults.model_validate(defaults)
        )
        write_json(self.root / "parsing-defaults.json", validated.model_dump(mode="json"))
        return validated

    def list_ingestion_pipelines(self) -> list[dict]:
        """Load saved named ingestion pipelines sorted by updated_at descending."""
        path = self.root / "ingestion-pipelines.json"
        if not path.is_file():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        items = [item for item in raw if isinstance(item, dict)]
        items.sort(key=lambda item: float(item.get("updated_at") or 0.0), reverse=True)
        return items

    def save_ingestion_pipeline(self, pipeline: dict) -> dict:
        """Upsert a named ingestion pipeline by id and atomically persist to disk."""
        items = [item for item in self.list_ingestion_pipelines() if item.get("id") != pipeline["id"]]
        items.insert(0, pipeline)
        write_json(self.root / "ingestion-pipelines.json", items)
        return pipeline

    def delete_ingestion_pipeline(self, pipeline_id: str) -> bool:
        """Delete a saved ingestion pipeline by id; return True if removed."""
        items = self.list_ingestion_pipelines()
        remaining = [item for item in items if item.get("id") != pipeline_id]
        if len(remaining) == len(items):
            return False
        write_json(self.root / "ingestion-pipelines.json", remaining)
        return True

    def workspace_id(self) -> str:
        """Return a stable short identifier derived from the resolved workspace path."""
        return digest(str(self.root.resolve()))[:16]

    def load_flowgraph_draft(self) -> dict | None:
        """Load the persisted working FlowGraph draft, returning None if absent or invalid."""
        from pydantic import ValidationError

        from raglab.graphs import Graph

        path = self.root / "flowgraph-draft.json"
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not raw.get("graph"):
                return None
            normalized_graph = Graph.model_validate(raw["graph"]).normalized().model_dump(mode="json")
            return {**raw, "graph": normalized_graph}
        except (OSError, ValueError, ValidationError, KeyError, TypeError):
            return None

    def save_flowgraph_draft(self, draft: dict) -> dict:
        """Atomically persist the working FlowGraph draft on disk."""
        write_json(self.root / "flowgraph-draft.json", draft)
        return draft

    def load_ui_preferences(self) -> dict:
        """Load persisted workspace UI preferences (`theme`, `locale`, `advisor_beta`)."""
        defaults = {"configured": False, "theme": "light", "locale": "en", "advisor_beta": False}
        path = self.root / "ui-preferences.json"
        if not path.is_file():
            return defaults
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return defaults
            theme = "dark" if raw.get("theme") == "dark" else "light"
            locale = "it" if raw.get("locale") == "it" else "en"
            advisor_beta = bool(raw.get("advisor_beta", False))
            return {"configured": True, "theme": theme, "locale": locale, "advisor_beta": advisor_beta}
        except (OSError, ValueError, TypeError):
            return defaults

    def save_ui_preferences(self, prefs: dict) -> dict:
        """Merge and atomically persist workspace UI preferences on disk."""
        current = self.load_ui_preferences()
        merged = {
            "theme": "dark" if prefs.get("theme", current["theme"]) == "dark" else "light",
            "locale": "it" if prefs.get("locale", current["locale"]) == "it" else "en",
            "advisor_beta": bool(prefs.get("advisor_beta", current["advisor_beta"])),
        }
        write_json(self.root / "ui-preferences.json", merged)
        return {"configured": True, **merged}
