"""Authorize before lookup, share public content and route each subscription update once."""

from collections.abc import Callable, Iterable
from pathlib import Path

import httpx

from ..proactive.router import evaluate_signal
from ..storage import instant, shared_root
from ..studio.forge import bot_home, read_blueprint
from .cache import MediaCache
from .models import ConnectorError, MediaItem, Platform, failure, sanitized
from .registry import CONNECTORS, connector_for


def allowed(home):
    blueprint = read_blueprint(home)
    return (
        blueprint.allowed_connectors
        if blueprint and blueprint.allowed_connectors
        else list(CONNECTORS)
    )


def authorize(home, platform):
    if platform not in allowed(home):
        raise failure(platform, "policy_denied")


def _validate(item: MediaItem, platform: Platform) -> MediaItem:
    if not isinstance(item, MediaItem) or item.platform != platform:
        raise failure(platform, "network_error")
    canonical, key = CONNECTORS[platform].canonicalize(item.canonical_url)
    if not key or key != item.external_id or canonical != item.canonical_url:
        raise failure(platform, "network_error")
    return sanitized(item)


def fetch_media(
    home: Path,
    url: str,
    *,
    refresh: bool = False,
    fetcher: Callable[[str], MediaItem] | None = None,
) -> MediaItem:
    source = connector_for(url.strip())
    authorize(home, source.platform)
    canonical, key = source.canonicalize(url.strip())
    cache = MediaCache(shared_root(home))
    if key and not refresh and (hit := cache.get(canonical)):
        return hit
    with cache.fetching(source.platform, canonical):
        if key and not refresh and (hit := cache.get(canonical)):
            return hit
        try:
            if not fetcher and source.is_short(canonical):
                resolved = source.resolve(canonical)
                if isinstance(resolved, str):
                    item = fetch_media(home, resolved, refresh=refresh)
                    cache.remember_alias(canonical, item.canonical_url)
                    return item
                item = _validate(resolved, source.platform)
            else:
                item = _validate((fetcher or source.fetch)(canonical), source.platform)
            if key and not source.is_short(canonical) and item.external_id != key:
                raise failure(source.platform, "not_found")
        except (httpx.HTTPError, OSError) as exc:
            raise failure(source.platform, "network_error") from exc
        return cache.save(item, alias=canonical if key else None)


def _latest(home, sub):
    source = CONNECTORS[sub["platform"]]
    url = source.target_url(sub["target"])
    if source.canonicalize(url)[1]:
        return [fetch_media(home, url)]
    return source.feed(url)


def _route(root, cache, sub, item, now):
    cached = item.from_cache
    item = _validate(item, sub["platform"])
    key = sub["id"]
    if not cache.claim(key, item.content_hash):
        return
    try:
        if not cached:
            # A listing excerpt must not replace richer comments or a transcript.
            cache.save(item, preserve=True)
        return evaluate_signal(
            root,
            dict(
                source="connector:" + item.platform,
                bot=sub["bot_slug"],
                title=item.title,
                body=item.text_or_transcript,
                tags=sub["tags"],
            ),
            now=now,
        )
    except Exception:
        cache.release(key, item.content_hash)
        raise


def poll_subscriptions(
    home: Path,
    bot_slug: str | None = None,
    *,
    feed_fetcher: Callable[[dict], Iterable[MediaItem]] | None = None,
    now=None,
):
    root = shared_root(home)
    cache = MediaCache(root)
    moment = instant(now)
    result = dict(
        checked=0,
        new_items=0,
        routed={"urgent": 0, "inbox": 0, "suppressed": 0},
        errors=[],
    )
    for sub in cache.subscriptions(bot_slug):
        if not sub["enabled"]:
            continue
        result["checked"] += 1
        error = None
        try:
            owner = bot_home(home, sub["bot_slug"])
            authorize(owner, sub["platform"])
            items = feed_fetcher(sub) if feed_fetcher else _latest(owner, sub)
            for item in items:
                if decision := _route(root, cache, sub, item, moment):
                    result["new_items"] += 1
                    result["routed"][decision.route] += 1
        except ConnectorError as exc:
            error = exc
        except (
            LookupError,
            AttributeError,
            ValueError,
            TypeError,
            OSError,
            OverflowError,
            httpx.HTTPError,
        ):
            error = failure(sub["platform"], "network_error")
        if error:
            result["errors"].append({"subscription_id": sub["id"], **error.detail()})
        cache.checked(sub["id"], moment, error)
    return result
