"""Single dispatch table shared by tools, subscriptions and dashboard discovery."""

from .bilibili import Bilibili
from .douyin import Douyin
from .models import MediaConnector, Platform, failure
from .reddit import Reddit
from .x import X

CONNECTORS: dict[Platform, MediaConnector] = {
    "x": X(),
    "reddit": Reddit(),
    "bilibili": Bilibili(),
    "douyin": Douyin(),
}


def connector_for(url: str) -> MediaConnector:
    for connector in CONNECTORS.values():
        if connector.matches(url):
            return connector
    raise failure("unknown", "unsupported_url")
