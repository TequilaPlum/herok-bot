"""Authenticated profile-scoped source management and shared media previews."""

from pydantic import BaseModel, ConfigDict, Field

from ..connectors.cache import MediaCache
from ..connectors.models import Platform
from ..connectors.registry import CONNECTORS
from ..connectors.service import allowed, authorize, fetch_media, poll_subscriptions
from ..storage import profile_name, shared_root


class Fetch(BaseModel):
    url: str = Field(min_length=1, max_length=4096)
    refresh: bool = False


class Subscription(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: Platform
    target: str = Field(min_length=1, max_length=512)
    label: str = Field(default="", max_length=128)
    tags: list[str] = Field(default_factory=list, max_length=30)
    enabled: bool = True


def mount(api, Home):
    @api.get("/connectors/platforms")
    def platforms():
        return [
            {"platform": platform, "description": source.description}
            for platform, source in CONNECTORS.items()
        ]

    @api.post("/connectors/fetch")
    def fetch(home: Home, body: Fetch):
        return fetch_media(home, **body.model_dump())

    @api.get("/connectors/cache")
    def recent(home: Home):
        return MediaCache(shared_root(home)).recent(allowed(home))

    @api.get("/connectors/subscriptions")
    def subscriptions(home: Home):
        return MediaCache(shared_root(home)).subscriptions(profile_name(home))

    @api.post("/connectors/subscriptions")
    def subscribe(home: Home, body: Subscription):
        authorize(home, body.platform)
        return MediaCache(shared_root(home)).subscribe(
            profile_name(home), **body.model_dump()
        )

    @api.delete("/connectors/subscriptions/{id}")
    def delete(home: Home, id: int):
        return MediaCache(shared_root(home)).delete(profile_name(home), id)

    @api.post("/connectors/subscriptions/poll")
    def poll(home: Home):
        return poll_subscriptions(home, profile_name(home))
