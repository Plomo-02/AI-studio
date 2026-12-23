from typing import Annotated

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from raglab.i18n import tr
from raglab.pipeline_models import MemoryConfig, RewriteConfig
from raglab.storage import ResourceNotFoundError

Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class CreateConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    title: str = Field(default="", max_length=80)
    config: MemoryConfig = Field(default_factory=MemoryConfig)


class UpdateConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=80)
    config: MemoryConfig


class PatchConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int | None = Field(default=None, ge=0)
    title: str | None = Field(default=None, min_length=1, max_length=80)
    config: MemoryConfig | None = None


def install(app, store, locks, current_index):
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
        current_index(body.index_id)
        title = body.title.strip() or tr("Nuova conversazione", "New conversation")
        return store.create_conversation(body.index_id, title, body.config.model_dump(mode="json"))

    @app.get("/api/conversations/{identifier}")
    def detail(identifier: Identifier):
        return {**session(identifier), "messages": store.conversation_turns(identifier, limit=200)}

    @app.post("/api/conversations/{identifier}/settings")
    def settings(identifier: Identifier, body: UpdateConversation):
        with locks.hold(
            f"conversation:{identifier}",
            tr(
                "Attendi la fine dell'operazione sulla conversazione",
                "Wait for the conversation operation to finish",
            ),
        ):
            session(identifier)
            try:
                return store.update_conversation(
                    identifier, body.revision, body.title, body.config.model_dump(mode="json")
                )
            except ValueError as error:
                raise HTTPException(409, str(error)) from None

    @app.patch("/api/conversations/{identifier}")
    def patch(identifier: Identifier, body: PatchConversation):
        if body.title is not None and not body.title.strip():
            raise HTTPException(
                422,
                tr("Inserisci un nome valido per la conversazione", "Enter a valid conversation name"),
            )
        with locks.hold(
            f"conversation:{identifier}",
            tr(
                "Attendi la fine dell'operazione sulla conversazione",
                "Wait for the conversation operation to finish",
            ),
        ):
            current = session(identifier)
            revision = current["revision"] if body.revision is None else body.revision
            title = body.title.strip() if body.title is not None else current["title"]
            config = body.config.model_dump(mode="json") if body.config is not None else current["config"]
            try:
                return store.update_conversation(identifier, revision, title, config)
            except ValueError as error:
                raise HTTPException(409, str(error)) from None

    @app.delete("/api/conversations/{identifier}")
    def remove(identifier: Identifier):
        with locks.hold(
            f"conversation:{identifier}",
            tr(
                "Attendi la fine dell'operazione sulla conversazione",
                "Wait for the conversation operation to finish",
            ),
        ):
            try:
                store.delete_conversation(identifier)
                return {"deleted": True}
            except ResourceNotFoundError as error:
                raise HTTPException(404, str(error)) from None

    @app.get("/api/conversations/{identifier}/export")
    def export(identifier: Identifier):
        value = session(identifier)
        return JSONResponse(
            {**value, "messages": store.conversation_turns(identifier, limit=max(1, value["turns"]))},
            headers={"Content-Disposition": f'attachment; filename="chat-{identifier[:8]}.json"'},
        )
