"""Per-request profile binding and error mapping for dashboard operations."""

from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from ..connectors.models import ConnectorError
from ..handoff.store import Handoffs
from ..studio.blueprints import PRESETS, BotBlueprint, generate_blueprint
from ..studio.forge import clone_bot, ensure_plugin_enabled, forge_bot, list_bots
from . import chat, connectors, files, memory, proactive


class DomainRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except ConnectorError as exc:
                status = {"unsupported_url": 400, "policy_denied": 403}.get(exc.code, 502)
                return JSONResponse(exc.detail(), status_code=status)
            except LookupError as exc:
                raise HTTPException(404, "Unknown record or bot") from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

        return handle


class Preview(BaseModel):
    prompt: str = Field(default="", max_length=4000)
    preset_id: str | None = None


class CreateBot(BaseModel):
    blueprint: BotBlueprint
    inherit_model: bool = True


class AttachPlugin(BaseModel):
    force: bool = False


class Clone(BaseModel):
    new_slug: str
    new_display_name: str | None = None


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_bot: str
    goal: str = Field(min_length=1, max_length=4000)
    known_facts: str | list[str] = ""
    artifacts: str | list[str] = ""


class Transition(BaseModel):
    status: Literal["running", "completed", "failed", "needs_approval"]
    result_summary: str = ""
    error: str = ""
    target_session_id: str = ""


def mount(router, dashboard):
    def active_home():
        return dashboard.services.profile_home

    Home = Annotated[Path, Depends(active_home)]
    api = APIRouter(route_class=DomainRoute)

    @api.get("/studio/presets")
    def presets():
        return PRESETS

    @api.post("/studio/blueprint")
    def preview(body: Preview) -> BotBlueprint:
        return generate_blueprint(**body.model_dump())

    @api.get("/studio/bots")
    def bots(home: Home):
        return list_bots(home)

    @api.post("/studio/bots")
    def create(home: Home, body: CreateBot):
        return forge_bot(home, body.blueprint, body.inherit_model)

    @api.post("/studio/bots/{slug}/clone")
    def clone(home: Home, slug: str, body: Clone):
        return clone_bot(home, slug, **body.model_dump())

    @api.post("/studio/bots/{slug}/attach-plugin")
    def attach_plugin(home: Home, slug: str, body: AttachPlugin | None = None):
        return ensure_plugin_enabled(home, slug, force=body.force if body else False)

    @api.get("/handoffs")
    def handoffs(home: Home):
        return Handoffs(home).list()

    @api.post("/handoffs/dispatch")
    def dispatch(home: Home, body: Task):
        return Handoffs(home).create("dispatch_task", **body.model_dump())

    @api.post("/handoffs/todo")
    def todo(home: Home, body: Task):
        return Handoffs(home).create("queue_todo", **body.model_dump())

    @api.post("/handoffs/{id}/status")
    def status(home: Home, id: int, body: Transition):
        return Handoffs(home).transition(id, **body.model_dump())

    @api.post("/handoffs/{id}/bring-back")
    def bring_back(home: Home, id: int):
        return Handoffs(home).bring_back(id)

    chat.mount(api, dashboard)
    files.mount(api, Home)
    connectors.mount(api, Home)
    memory.mount(api, Home, dashboard)
    proactive.mount(api, Home, dashboard)
    router.include_router(api)
