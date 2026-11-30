"""Account locali, sessioni revocabili e credenziali cifrate lato server."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from raglab.embeddings import EmbeddingConfig
from raglab.generation import DEFAULT_MODEL
from raglab.pdf_models import ParsingDefaults
from raglab.pipeline_models import ModelName
from raglab.secrets import SecretStore
from raglab.storage import configure_sqlite


class UserSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: ModelName = DEFAULT_MODEL
    vision_model: ModelName = "google/gemini-2.5-flash-lite"
    providers: str = Field(default="", max_length=500)
    reasoning: str = Field(default="default", pattern="^(default|true|false)$")
    timeout: int = Field(default=120, ge=10, le=300)
    output_tokens: int = Field(default=1536, ge=128, le=8192)
    total_tokens: int = Field(default=40000, ge=2000, le=500000)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    parsing: ParsingDefaults = Field(default_factory=ParsingDefaults)

    def runtime(self, key):
        return {
            "OPENROUTER_API_KEY": key,
            "RAG_LLM_MODEL": self.model,
            "RAG_LLM_PROVIDERS": self.providers,
            "RAG_LLM_REASONING_ENABLED": self.reasoning,
            "RAG_LLM_TIMEOUT_SECONDS": str(self.timeout),
            "RAG_LLM_MAX_OUTPUT_TOKENS": str(self.output_tokens),
            "RAG_LLM_MAX_TOTAL_TOKENS": str(self.total_tokens),
            "vision_model": self.vision_model,
            "embedding": self.embedding.model_dump(),
            "parsing_defaults": self.parsing.model_dump(),
        }


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64 * 1024 * 1024)


class Accounts:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.directory = self.root / ".accounts"
        self.secrets = SecretStore(self.directory / "master.key")
        self.cipher = self.secrets.fernet
        self.transient_keys = {}
        self.lock = threading.RLock()
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, salt BLOB NOT NULL,
                    password BLOB NOT NULL, settings TEXT NOT NULL, api_key BLOB,
                    owner INTEGER NOT NULL, created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at REAL NOT NULL
                );
            """)

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.directory / "accounts.sqlite3", timeout=10)
        try:
            configure_sqlite(connection)
            with connection:
                yield connection
        finally:
            connection.close()

    def has_users(self):
        with self.db() as db:
            return db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def register(self, username, password, claim_existing=False):
        salt, identifier = secrets.token_bytes(16), uuid4().hex
        hashed = password_hash(password, salt)
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            first = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
            owner = first and claim_existing
            db.execute(
                "INSERT INTO users VALUES (?,?,?,?,?,?,?,?)",
                (
                    identifier,
                    username.casefold(),
                    salt,
                    hashed,
                    UserSettings().model_dump_json(),
                    None,
                    int(owner),
                    time.time(),
                ),
            )
        return self.user(identifier)

    def login(self, username, password):
        with self.db() as db:
            row = db.execute(
                "SELECT id,salt,password FROM users WHERE username=?", (username.casefold(),)
            ).fetchone()
        salt = row[1] if row else bytes(16)
        computed = password_hash(password, salt)
        if not row or not hmac.compare_digest(computed, row[2]):
            raise ValueError("Nome utente o password non validi")
        return self.user(row[0])

    def user(self, identifier):
        with self.db() as db:
            row = db.execute(
                "SELECT id,username,settings,api_key,owner FROM users WHERE id=?", (identifier,)
            ).fetchone()
        if row is None:
            raise ValueError("Account non disponibile")
        return {
            "id": row[0],
            "username": row[1],
            "settings": json.loads(row[2]),
            "encrypted_key": row[3],
            "owner": bool(row[4]),
        }

    def workspace(self, user):
        return self.root if user["owner"] else self.directory / "users" / user["id"]

    def key(self, user):
        with self.lock:
            transient = self.transient_keys.get(user["id"])
        if transient is not None:
            return transient
        return self.secrets.decrypt(user["encrypted_key"]) if user["encrypted_key"] else ""

    def public(self, user):
        return {
            "id": user["id"],
            "username": user["username"],
            "owner": user["owner"],
            "settings": UserSettings.model_validate(user["settings"]).model_dump(),
            "key_configured": bool(self.key(user)),
            "key_persisted": bool(user["encrypted_key"]),
            "local_key_available": bool(
                user["owner"] and (os.getenv("OPENROUTER_API_KEY") or os.getenv("RAG_LLM_API_KEY"))
            ),
        }

    def save(self, user, config, action="keep", key="", persist=True):
        encrypted = user["encrypted_key"]
        with self.lock:
            if action == "replace":
                if not key.strip() or len(key) > 2048:
                    raise ValueError("Chiave API vuota o troppo lunga")
                if persist:
                    encrypted = self.secrets.encrypt(key.strip()).encode("ascii")
                    self.transient_keys.pop(user["id"], None)
                else:
                    encrypted = None
                    self.transient_keys[user["id"]] = key.strip()
            elif action == "remove":
                encrypted = None
                self.transient_keys.pop(user["id"], None)
        with self.db() as db:
            db.execute(
                "UPDATE users SET settings=?,api_key=? WHERE id=?",
                (config.model_dump_json(), encrypted, user["id"]),
            )
        return self.user(user["id"])

    def start_session(self, user):
        token = secrets.token_urlsafe(32)
        with self.db() as db:
            db.execute("DELETE FROM sessions WHERE expires_at<?", (time.time(),))
            db.execute(
                "INSERT INTO sessions VALUES (?,?,?)",
                (hashlib.sha256(token.encode()).hexdigest(), user["id"], time.time() + 604800),
            )
        return token

    def session(self, token):
        if not token or len(token) > 200:
            return None
        with self.db() as db:
            row = db.execute(
                "SELECT user_id FROM sessions WHERE token_hash=? AND expires_at>?",
                (hashlib.sha256(token.encode()).hexdigest(), time.time()),
            ).fetchone()
        return self.user(row[0]) if row else None

    def logout(self, token):
        with self.db() as db:
            db.execute(
                "DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),)
            )
