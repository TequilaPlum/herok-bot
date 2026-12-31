"""Authenticated user edits. The caller cannot select another profile's private ledger."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..memory.distill_state import all_statuses
from ..memory.distiller import distill_bot
from ..memory.event_bus import EventBus
from ..memory.private_memory import PrivateMemory
from ..memory.shared_core import SharedCore
from ..storage import profile_name, shared_root

Importance = Literal["low", "normal", "high", "urgent"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Fact(Input):
    id: int | None = None
    category: Literal["identity", "schedule", "health", "goal", "preference", "constraint"]
    title: str
    content: str
    tags: list[str] = []
    allowed_bots: list[str] = []


class Event(Input):
    id: int | None = None
    title: str
    summary: str = ""
    event_time: str
    importance: Importance = "normal"
    tags: list[str] = []


class Share(Input):
    topic: str
    summary: str
    target_bots: list[str] = []
    target_tags: list[str] = []
    event_time: str = ""
    importance: Importance = "normal"
    ttl_days: int = Field(default=7, ge=1, le=365)


class Memory(Input):
    topic_key: str
    content: str
    tier: Literal["P1", "P2"] = "P1"
    evidence: str = ""
    expires_at: str | None = None


class Rollback(Input):
    version: int


class DistillRequest(Input):
    force: bool = Field(default=False, strict=True)


def mount(api, Home, dashboard):
    @api.get("/memory/distill/status")
    def distill_status(home: Home):
        return all_statuses(home)

    @api.post("/memory/distill/run")
    def run_distill(home: Home, body: DistillRequest | None = None):
        services = dashboard.services
        return distill_bot(home, services.sessions, services.llm, force=body.force if body else False)

    @api.get("/memory/shared-core")
    def core(home: Home, all_scopes: bool = False):
        store = SharedCore(shared_root(home))
        scope = None if all_scopes else profile_name(home)
        return {"facts": store.facts(scope), "events": store.events()}

    @api.post("/memory/shared-core/facts")
    def save_fact(home: Home, body: Fact):
        return SharedCore(shared_root(home)).save_fact(**body.model_dump())

    @api.delete("/memory/shared-core/facts/{id}")
    def remove_fact(home: Home, id: int):
        return SharedCore(shared_root(home)).revoke("facts", id)

    @api.post("/memory/shared-core/events")
    def save_event(home: Home, body: Event):
        return SharedCore(shared_root(home)).save_event(source_bot=profile_name(home), **body.model_dump())

    @api.delete("/memory/shared-core/events/{id}")
    def remove_event(home: Home, id: int):
        return SharedCore(shared_root(home)).revoke("events", id)

    @api.get("/memory/team-events")
    def team(home: Home):
        return EventBus(shared_root(home)).feed()

    @api.post("/memory/team-events")
    def publish(home: Home, body: Share):
        receipt = EventBus(shared_root(home)).publish_event(profile_name(home), **body.model_dump())
        if receipt.get("route") == "urgent":
            dashboard.services.events.emit("urgent", {"event_id": receipt["id"]})
        return receipt

    @api.post("/memory/team-events/{id}/revoke")
    def revoke(home: Home, id: int):
        return EventBus(shared_root(home)).revoke_event(id)

    @api.get("/memory/private")
    def private(home: Home, conversation_id: str | None = None):
        memory = PrivateMemory(home)
        return {
            "facts": memory.memories(),
            "versions": memory.versions(),
            "styles": memory.styles(),
            "focus": memory.focus(conversation_id) if conversation_id else None,
        }

    @api.post("/memory/private/facts")
    def remember(home: Home, body: Memory):
        return PrivateMemory(home).remember(**body.model_dump())

    @api.post("/memory/private/facts/{id}/forget")
    def forget(home: Home, id: int):
        return PrivateMemory(home).forget(id)

    @api.post("/memory/private/rollback")
    def rollback(home: Home, body: Rollback):
        return PrivateMemory(home).rollback(body.version)
