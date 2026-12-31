"""Notification center, subscriptions and next-turn prompts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..proactive.health import health_lamps
from ..proactive.inbox import Center
from ..proactive.push import push_status, send_test_push, subscribe, unsubscribe
from ..proactive.router import RoutingDecision, evaluate_signal
from ..proactive.routines import list_routines, update_routine
from ..proactive.suggestions import get_next_suggestions
from ..storage import profile_name, shared_root


class Signal(BaseModel):
    source: str = "external"
    bot: str | None = None
    title: str = Field(max_length=160)
    body: str = Field(max_length=16000)
    tags: list[str] = []
    is_error: bool = False
    severity: Literal["low", "normal", "high", "urgent", "error", "failure", "failed"] = "normal"


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_hour: int = Field(default=22, ge=0, le=23)
    end_hour: int = Field(default=8, ge=0, le=23)
    timezone: str = "Asia/Shanghai"
    snooze_until: str | None = None
    muted_topics: list[str] = []
    muted_bots: list[str] = []


class Routine(BaseModel):
    enabled: bool | None = None
    schedule: str | None = None


class Endpoint(BaseModel):
    endpoint: str = Field(max_length=4096)


class Subscription(Endpoint):
    keys: dict[str, str]


def mount(api, Home, dashboard):
    @api.get("/proactive/inbox")
    def inbox(home: Home):
        return Center(shared_root(home)).items()

    @api.post("/proactive/inbox/{id}/read")
    def read(home: Home, id: int):
        return Center(shared_root(home)).mark(id, "read_at")

    @api.post("/proactive/inbox/{id}/dismiss")
    def dismiss(home: Home, id: int):
        return Center(shared_root(home)).mark(id, "dismissed_at")

    @api.post("/proactive/evaluate")
    def evaluate(home: Home, body: Signal) -> RoutingDecision:
        signal = body.model_dump()
        signal["bot"] = body.bot or profile_name(home)
        decision = evaluate_signal(shared_root(home), signal)
        if decision.route == "urgent":
            dashboard.services.events.emit("urgent", {"item_id": decision.item_id})
        return decision

    @api.get("/proactive/preferences")
    def preferences(home: Home):
        return Center(shared_root(home)).preferences()

    @api.put("/proactive/preferences")
    def configure(home: Home, body: Preferences):
        return Center(shared_root(home)).configure(**body.model_dump(exclude_unset=True))

    @api.get("/proactive/routines")
    def routines():
        return list_routines(dashboard.services)

    @api.patch("/proactive/routines/{id}")
    def edit(id: int, body: Routine):
        return update_routine(dashboard.services, id, **body.model_dump())

    @api.get("/proactive/push/status")
    def status(home: Home):
        return push_status(shared_root(home))

    @api.post("/proactive/push/subscribe")
    def register(home: Home, body: Subscription):
        return subscribe(shared_root(home), **body.model_dump())

    @api.delete("/proactive/push/subscribe")
    def remove(home: Home, body: Endpoint):
        return unsubscribe(shared_root(home), body.endpoint)

    @api.post("/proactive/push/test")
    def test(home: Home):
        return send_test_push(shared_root(home))

    @api.get("/proactive/health")
    def health(home: Home):
        return health_lamps(home, dashboard.services)

    @api.get("/suggestions")
    def suggestions(home: Home, conversation_id: str | None = None, recent_media: str | None = None):
        return get_next_suggestions(home, profile_name(home), conversation_id, recent_media)
