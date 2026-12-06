"""Frontend autenticato con API, dati e runtime indipendenti per account."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from raglab.accounts import Accounts, UserSettings
from raglab.api import create_app as create_workspace_app
from raglab.config import PlatformConfig
from raglab.http_client import close_http_clients, pooled_client
from raglab.locks import ResourceLockRegistry
from raglab.observability import flush as flush_observability
from raglab.pdf_models import ParsingDefaults
from raglab.runtime import settings

COOKIE = "raglab_session"


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=60, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=10, max_length=256)
    claim_existing: bool = False


class SaveSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: UserSettings
    key_action: Literal["keep", "replace", "remove"] = "keep"
    api_key: str = Field(default="", max_length=2048, repr=False)
    persist_key: bool = True


def create_app(
    workspace=Path("workspace"),
    tokenizer_dir=Path(".cache/e5-tokenizer"),
    *,
    workspace_factory=None,
    config: PlatformConfig | None = None,
    allow_local_execution: bool | None = None,
):
    load_dotenv(Path.cwd() / ".env", override=False)
    platform_config = config or PlatformConfig.from_env()
    if allow_local_execution is not None:
        platform_config = replace(platform_config, allow_local_execution=allow_local_execution)
    local_execution_override: bool | None = (
        allow_local_execution
        if allow_local_execution is not None
        else (config.allow_local_execution if config is not None else None)
    )
    accounts = Accounts(workspace)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        close_http_clients()
        flush_observability()

    app = FastAPI(title="AI Studio · account personali", lifespan=lifespan)
    app.state.accounts = accounts
    app.state.config = platform_config
    app.state.local_execution_override = local_execution_override
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(platform_config.allowed_hosts))
    workspaces, apps_lock, attempts = {}, threading.RLock(), {}
    catalog, catalog_lock = {"at": None, "models": []}, threading.Lock()

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        # I payload dei form possono contenere segreti: mai rifletterli negli errori.
        return JSONResponse(
            {"detail": [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]},
            status_code=422,
        )

    def inner(user):
        with apps_lock:
            if user["id"] not in workspaces:
                if workspace_factory is None:
                    workspace_app = create_workspace_app(
                        accounts.workspace(user),
                        tokenizer_dir,
                        config=platform_config,
                        allow_local_execution=local_execution_override,
                    )
                else:
                    workspace_app = workspace_factory(accounts.workspace(user), tokenizer_dir)
                    workspace_app.state.config = platform_config
                    if local_execution_override is not None:
                        workspace_app.state.local_execution_override = local_execution_override
                    if not hasattr(workspace_app.state, "locks"):
                        workspace_app.state.locks = ResourceLockRegistry()
                workspaces[user["id"]] = workspace_app
            return workspaces[user["id"]]

    @app.middleware("http")
    async def authentication(request: Request, call_next):
        path = request.url.path
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if not platform_config.is_origin_allowed(origin):
                return JSONResponse({"detail": "Origine non consentita"}, status_code=403)
        user = accounts.session(request.cookies.get(COOKIE, ""))
        public = path in {
            "/",
            "/api/auth/status",
            "/api/auth/register",
            "/api/auth/login",
        } or path.startswith("/assets/")
        if not public and user is None:
            return JSONResponse({"detail": "Accedi al tuo account"}, status_code=401)
        request.state.user = user
        token = settings.set(
            UserSettings.model_validate(user["settings"]).runtime(accounts.key(user)) if user else {}
        )
        try:
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "same-origin"
            return response
        finally:
            settings.reset(token)

    def session_response(user, request):
        response = JSONResponse(accounts.public(user))
        response.set_cookie(
            COOKIE,
            accounts.start_session(user),
            httponly=True,
            secure=platform_config.cookie_secure,
            samesite=platform_config.cookie_samesite,
            max_age=604800,
        )
        return response

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        return {
            "managed": True,
            "has_users": accounts.has_users(),
            "user": accounts.public(request.state.user) if request.state.user else None,
        }

    @app.post("/api/auth/{action}")
    def authenticate(action: str, body: Login, request: Request):
        if action not in {"register", "login"}:
            raise HTTPException(404)
        address = request.client.host if request.client else "unknown"
        with apps_lock:
            now = time.monotonic()
            if len(attempts) > 10000:
                attempts.clear()
            failures = [t for t in attempts.get(address, []) if t > now - 60]
            if len(failures) >= 8:
                raise HTTPException(429, "Troppi tentativi; riprovare tra un minuto")
            attempts[address] = failures + [now]
        try:
            user = (
                accounts.register(body.username, body.password, body.claim_existing)
                if action == "register"
                else accounts.login(body.username, body.password)
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Nome utente già utilizzato") from None
        except ValueError as error:
            raise HTTPException(401, str(error)) from None
        return session_response(user, request)

    @app.post("/api/account/logout")
    def logout(request: Request):
        accounts.logout(request.cookies.get(COOKIE, ""))
        response = JSONResponse({"status": "logged_out"})
        response.delete_cookie(
            COOKIE,
            httponly=True,
            secure=platform_config.cookie_secure,
            samesite=platform_config.cookie_samesite,
        )
        return response

    @app.get("/api/account")
    def account(request: Request):
        return accounts.public(request.state.user)

    @app.post("/api/account/settings")
    def save_settings(body: SaveSettings, request: Request):
        workspace_app = inner(request.state.user)
        with workspace_app.state.locks.hold(
            "account_settings", "Attendere la fine del salvataggio delle impostazioni"
        ):
            try:
                if "parsing" not in body.settings.model_fields_set:
                    previous = UserSettings.model_validate(
                        accounts.user(request.state.user["id"])["settings"]
                    )
                    body.settings = body.settings.model_copy(update={"parsing": previous.parsing})
                if body.settings.embedding.multimodal_mode != "text":
                    candidates = models_catalog()["models"]
                    model = next(
                        (
                            m
                            for m in candidates
                            if m["kind"] == "embedding" and m["id"] == body.settings.embedding.model
                        ),
                        None,
                    )
                    if model is None or "image" not in model["input_modalities"]:
                        raise ValueError(
                            "Il modello embedding non risulta compatibile con immagini nel catalogo "
                            "OpenRouter"
                        )
                if body.settings.embedding.query_template.count(
                    "{}"
                ) != 1 or "{" in body.settings.embedding.query_template.replace("{}", ""):
                    raise ValueError("Il template embedding deve contenere un solo segnaposto {}")
                user = accounts.save(
                    request.state.user, body.settings, body.key_action, body.api_key, body.persist_key
                )
                return accounts.public(user)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None

    @app.get("/api/account/parsing-defaults")
    def parsing_defaults(request: Request):
        return UserSettings.model_validate(request.state.user["settings"]).parsing.model_dump()

    @app.post("/api/account/parsing-defaults")
    def save_parsing_defaults(body: ParsingDefaults, request: Request):
        workspace_app = inner(request.state.user)
        with workspace_app.state.locks.hold(
            "parsing_defaults", "Attendere la fine del salvataggio delle impostazioni di parsing"
        ):
            user = accounts.user(request.state.user["id"])
            config = UserSettings.model_validate(user["settings"]).model_copy(update={"parsing": body})
            return accounts.public(accounts.save(user, config))

    @app.post("/api/account/import-local-key")
    def import_local(request: Request):
        user = request.state.user
        if not user["owner"]:
            raise HTTPException(
                403, "La chiave locale è disponibile soltanto al proprietario del laboratorio"
            )
        key = os.getenv("OPENROUTER_API_KEY", "").strip() or os.getenv("RAG_LLM_API_KEY", "").strip()
        if not key:
            raise HTTPException(422, "Nessuna chiave locale configurata")
        return accounts.public(
            accounts.save(user, UserSettings.model_validate(user["settings"]), "replace", key, True)
        )

    @app.get("/api/models/catalog")
    def models_catalog():
        with catalog_lock:
            if catalog["at"] is None or (time.monotonic() - catalog["at"]) >= 300:
                try:
                    models = []
                    with pooled_client(timeout=30, follow_redirects=False) as client:
                        for kind, endpoint in (("chat", "models"), ("embedding", "embeddings/models")):
                            response = client.get("https://openrouter.ai/api/v1/" + endpoint)
                            response.raise_for_status()
                            for model in response.json()["data"]:
                                models.append(
                                    {
                                        "id": model["id"],
                                        "name": model.get("name", model["id"]),
                                        "kind": kind,
                                        "input_modalities": model.get("architecture", {}).get(
                                            "input_modalities", ["text"]
                                        ),
                                        "context_length": model.get("context_length"),
                                        "pricing": model.get("pricing"),
                                        "supported_parameters": model.get("supported_parameters", []),
                                        "recommended_dimensions": {
                                            "google/gemini-embedding-2": 3072,
                                            "google/gemini-embedding-2-preview": 3072,
                                            "amazon/titan-embed-image-v1": 1024,
                                            "qwen/qwen3-embedding-8b": 4096,
                                            "qwen/qwen3-embedding-4b": 2560,
                                            "openai/text-embedding-3-small": 1536,
                                            "openai/text-embedding-3-large": 3072,
                                        }.get(model["id"]),
                                    }
                                )
                    catalog.update(at=time.monotonic(), models=models)
                except (httpx.HTTPError, ValueError, KeyError):
                    raise HTTPException(
                        502, "Catalogo OpenRouter non disponibile; è possibile inserire manualmente gli ID"
                    ) from None
            return {"models": list(catalog["models"]), "source": "https://openrouter.ai/api/v1/models"}

    static_dir = Path(__file__).parent / "static"

    @app.get("/")
    def home():
        if not (static_dir / "index.html").is_file():
            raise HTTPException(503, "Compilare il frontend")
        return FileResponse(static_dir / "index.html")

    if (static_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"))

    async def dispatch(scope, receive, send):
        user = scope.get("state", {}).get("user")
        if user is None:
            await JSONResponse({"detail": "Accedi al tuo account"}, status_code=401)(scope, receive, send)
            return
        await inner(user)(scope, receive, send)

    app.mount("/", dispatch)
    return app
