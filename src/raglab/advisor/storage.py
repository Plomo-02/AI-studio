"""Durable jobs, atomic budgets and idempotent operations. Never stores runtime credentials."""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from raglab.generation import ConfigurationError
from raglab.models import digest


def now():
    return datetime.now(UTC).isoformat()


class BudgetExceeded(ConfigurationError):
    pass


class Repository:
    def __init__(self, store):
        self.store = store
        self.path = store.root / "advisor.sqlite3"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, request TEXT NOT NULL,
                    created TEXT NOT NULL, updated TEXT NOT NULL, owner_pid INTEGER,
                    report TEXT NOT NULL, calls INTEGER NOT NULL DEFAULT 0,
                    tokens INTEGER NOT NULL DEFAULT 0, tools INTEGER NOT NULL DEFAULT 0,
                    cancel INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS operations (
                    job_id TEXT NOT NULL, key TEXT NOT NULL, status TEXT NOT NULL, result TEXT,
                    PRIMARY KEY(job_id,key)
                );
                CREATE INDEX IF NOT EXISTS event_job ON events(job_id,sequence);
            """)
            # Replayed remote calls require an explicit decision if their outcome was not persisted.
            db.execute(
                "UPDATE jobs SET status='interrupted',updated=? WHERE status IN ('running','building') "
                "AND owner_pid != ?",
                (now(), os.getpid()),
            )

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def create(self, body):
        identifier = uuid4().hex
        timestamp = now()
        with self.db() as db:
            db.execute(
                "INSERT INTO jobs(id,status,request,created,updated,report) VALUES(?,?,?,?,?,?)",
                (identifier, "pending", body.model_dump_json(), timestamp, timestamp, "{}"),
            )
        self.event(identifier, "created", message="Consulenza creata")
        return self.get(identifier)

    def get(self, identifier):
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise ValueError("Consulenza non valida")
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("Consulenza non presente in questo account")
        value = dict(row)
        for key in ("request", "report"):
            value[key] = json.loads(value[key])
        value["budget"] = {
            "calls": value.pop("calls"),
            "estimated_tokens": value.pop("tokens"),
            "tool_calls": value.pop("tools"),
        }
        value.pop("owner_pid", None)
        return value

    def list(self):
        with self.db() as db:
            rows = db.execute("SELECT id FROM jobs ORDER BY created DESC LIMIT 50").fetchall()
        return [
            {k: v for k, v in self.get(row["id"]).items() if k not in {"report", "cancel"}} for row in rows
        ]

    def update(self, identifier, *, status=None, report=None, request=None, cancel=None):
        fields = {"updated": now()}
        if status is not None:
            fields.update(status=status, owner_pid=os.getpid())
        if report is not None:
            fields["report"] = json.dumps(report, ensure_ascii=False)
        if request is not None:
            fields["request"] = json.dumps(request, ensure_ascii=False)
        if cancel is not None:
            fields["cancel"] = int(cancel)
        with self.db() as db:
            db.execute(
                "UPDATE jobs SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
                (*fields.values(), identifier),
            )

    def event(self, identifier, kind, **payload):
        value = {"timestamp": now(), "kind": kind, **payload}
        with self.db() as db:
            cursor = db.execute(
                "INSERT INTO events(job_id,payload) VALUES(?,?)",
                (identifier, json.dumps(value, ensure_ascii=False)),
            )
            return cursor.lastrowid

    def events(self, identifier, after=0):
        self.get(identifier)
        with self.db() as db:
            rows = db.execute(
                "SELECT sequence,payload FROM events WHERE job_id=? AND sequence>? "
                "ORDER BY sequence LIMIT 500",
                (identifier, after),
            ).fetchall()
        return [{**json.loads(row["payload"]), "sequence": row["sequence"]} for row in rows]

    def reserve(self, identifier, *, calls=0, tokens=0, tools=0):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT request,calls,tokens,tools,cancel FROM jobs WHERE id=?", (identifier,)
            ).fetchone()
            body = json.loads(row["request"])
            if row["cancel"]:
                raise ConfigurationError("Consulenza interrotta dall'utente")
            if (
                row["calls"] + calls > body["max_api_calls"]
                or row["tokens"] + tokens > body["max_estimated_tokens"]
                or row["tools"] + tools > body["max_tool_calls"]
            ):
                raise BudgetExceeded("Budget complessivo del suggeritore raggiunto")
            db.execute(
                "UPDATE jobs SET calls=calls+?,tokens=tokens+?,tools=tools+? WHERE id=?",
                (calls, tokens, tools, identifier),
            )

    def operation(self, identifier, key, action):
        key = digest(key)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status,result FROM operations WHERE job_id=? AND key=?", (identifier, key)
            ).fetchone()
            if row:
                if row["status"] == "completed":
                    return json.loads(row["result"])
                raise ConfigurationError(
                    "Operazione con esito incerto: verifica il registro prima di ripeterla"
                )
            db.execute("INSERT INTO operations VALUES(?,?,?,NULL)", (identifier, key, "started"))
        try:
            result = action()
        except Exception:
            # Failed operations are intentionally not replayed silently (including remote timeouts).
            raise
        with self.db() as db:
            db.execute(
                "UPDATE operations SET status='completed',result=? WHERE job_id=? AND key=?",
                (json.dumps(result, ensure_ascii=False), identifier, key),
            )
        return result

    def allow_uncertain_retry(self, identifier):
        with self.db() as db:
            db.execute("DELETE FROM operations WHERE job_id=? AND status!='completed'", (identifier,))
        self.event(identifier, "retry_authorized", message="Ripetizione delle operazioni incerte autorizzata")


class DurableBudget:
    def __init__(self, repository, identifier):
        self.repository, self.identifier = repository, identifier

    def reserve(self, estimate):
        self.repository.reserve(self.identifier, calls=1, tokens=estimate)

    def summary(self):
        return self.repository.get(self.identifier)["budget"]
