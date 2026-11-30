from typing import Annotated

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from raglab.pipeline_models import MemoryConfig, RewriteConfig

Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class CreateConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    title: str = Field(default="Nuova conversazione", min_length=1, max_length=80)
    config: MemoryConfig = Field(default_factory=MemoryConfig)


class UpdateConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=80)
    config: MemoryConfig


def install(app, store, active, current_index):
    def session(identifier):
        try:
            return store.load_conversation(identifier)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/memory/catalog")
    def catalog():
        return {
            "memory_defaults": MemoryConfig().model_dump(mode="json"),
            "rewrite_defaults": RewriteConfig().model_dump(mode="json"),
        }

    @app.get("/api/conversations")
    def conversations(index_id: str | None = None):
        return store.list_conversations(current_index(index_id).id)

    @app.post("/api/conversations")
    def create(body: CreateConversation):
        if not active.acquire(blocking=False):
            raise HTTPException(409, "Attendi la fine dell'esecuzione")
        try:
            current_index(body.index_id)
            return store.create_conversation(body.index_id, body.title, body.config.model_dump(mode="json"))
        finally:
            active.release()

    @app.get("/api/conversations/{identifier}")
    def detail(identifier: Identifier):
        return {**session(identifier), "messages": store.conversation_turns(identifier, limit=200)}

    @app.post("/api/conversations/{identifier}/settings")
    def settings(identifier: Identifier, body: UpdateConversation):
        if not active.acquire(blocking=False):
            raise HTTPException(409, "Attendi la fine dell'esecuzione")
        try:
            session(identifier)
            try:
                return store.update_conversation(
                    identifier, body.revision, body.title, body.config.model_dump(mode="json")
                )
            except ValueError as error:
                raise HTTPException(409, str(error)) from None
        finally:
            active.release()

    @app.get("/api/conversations/{identifier}/export")
    def export(identifier: Identifier):
        value = session(identifier)
        return JSONResponse(
            {**value, "messages": store.conversation_turns(identifier, limit=max(1, value["turns"]))},
            headers={"Content-Disposition": f'attachment; filename="chat-{identifier[:8]}.json"'},
        )
