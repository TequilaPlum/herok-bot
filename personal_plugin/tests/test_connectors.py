"""Offline platform contracts and real cross-profile persistence + notification routing."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from time import sleep

import httpx
import pytest

from personal_plugin.connectors.cache import MediaCache
from personal_plugin.connectors.models import ConnectorError
from personal_plugin.connectors.registry import connector_for
from personal_plugin.connectors.service import fetch_media, poll_subscriptions
from personal_plugin.memory.shared_core import SharedCore
from personal_plugin.proactive.health import health_lamps
from personal_plugin.proactive.inbox import Center
from personal_plugin.storage import shared_root
from personal_plugin.studio.blueprints import generate_blueprint
from personal_plugin.studio.forge import forge_bot

NOW = datetime(2030, 1, 1, tzinfo=UTC)
X = "https://x.com/owner/status/42"
REDDIT = "https://www.reddit.com/r/ML/comments/abc"
BILI = "https://www.bilibili.com/video/BV1xx411c7mD"
DY = "https://www.douyin.com/video/123"
IMAGE = "https://example.org/image.jpg"
POST = dict(
    id="abc",
    subreddit="ML",
    title="News",
    author="Ada",
    selftext="Text",
    created_utc=1700000000,
    url=IMAGE,
)
TWEET = dict(
    id_str="42",
    user={"name": "Ada", "screen_name": "owner"},
    text="Text",
    created_at="2026-02-02T00:00:00Z",
    photos=[{"url": IMAGE}],
    replies=[{"text": "Good"}],
)
VIDEO = dict(
    bvid="BV1xx411c7mD",
    title="News",
    owner={"name": "Ada"},
    desc="Text",
    pic=IMAGE,
    pubdate=1700000000,
    cc_subtitle=[{"content": "Caption"}],
    replies=[{"content": {"message": "Good"}}],
)
CLIP = dict(
    aweme_id="123",
    author={"nickname": "Ada"},
    desc="Text",
    create_time=1700000000,
    video={"play_addr": {"url_list": [IMAGE]}},
    comments=[{"text": "Good"}],
)


def listing(*posts):
    return {"data": {"children": [{"data": post} for post in posts]}}


@pytest.mark.parametrize(
    "url,canonical,platform,payload",
    [
        ("https://twitter.com/owner/status/42?s=20", X, "x", TWEET),
        (
            REDDIT + "/title/?tracking",
            REDDIT,
            "reddit",
            [
                listing(POST),
                listing({"body": "Good", "replies": listing({"body": "Nested"})}),
            ],
        ),
        (BILI, BILI, "bilibili", {"code": 0, "data": VIDEO}),
        (DY, DY, "douyin", {"aweme_detail": CLIP}),
    ],
)
def test_normalization(url, canonical, platform, payload):
    connector = connector_for(url)
    item = connector.fetch(url, http_get=lambda _: payload)
    assert item.platform == platform and item.canonical_url == canonical
    assert item.author == "Ada" and item.title and item.published_at and item.fetched_at
    assert item.text_or_transcript == ("Caption" if platform == "bilibili" else "Text")
    assert item.top_comments == (
        ["Good", "Nested"] if platform == "reddit" else ["Good"]
    )
    assert IMAGE in item.media_urls and len(item.content_hash) == 64
    assert (
        connector.fetch(canonical, http_get=lambda _: payload).content_hash
        == item.content_hash
    )


def tweet(text="Text"):
    return connector_for(X).fetch(X, http_get=lambda _: {**TWEET, "text": text})


@pytest.mark.parametrize(
    "url,status,expected",
    [
        (X, 401, "auth_expired"),
        (X, 403, "auth_expired"),
        (DY, 403, "blocked"),
        (REDDIT, 403, "blocked"),
        (REDDIT, 429, "rate_limited"),
        (REDDIT, 404, "not_found"),
        (BILI, 503, "network_error"),
    ],
)
def test_http_errors(url, status, expected):
    with pytest.raises(ConnectorError) as caught:
        connector_for(url).fetch(url, http_get=lambda _: httpx.Response(status))
    error = caught.value
    assert error.code == expected and error.user_action
    assert error.retryable == (status in (429, 503))
    if url == X:
        assert error.user_action == "X 登录态已过期，请在共享浏览器中重新登录后重试"
    if url == DY:
        assert (
            error.user_action == "抖音触发风控或登录校验，请在共享浏览器完成验证后重试"
        )


@pytest.mark.parametrize(
    "url,response,code",
    [
        (
            X,
            httpx.Response(302, headers={"Location": "https://x.com/i/flow/login"}),
            "auth_expired",
        ),
        (DY, "<html>captcha 安全验证</html>", "blocked"),
        (DY, {"login_required": True}, "auth_expired"),
        (BILI, {"code": -412}, "blocked"),
        (REDDIT, httpx.Response(200, text="{bad"), "network_error"),
    ],
)
def test_walls(url, response, code):
    with pytest.raises(ConnectorError) as caught:
        connector_for(url).fetch(url, http_get=lambda _: response)
    assert caught.value.code == code


@pytest.mark.parametrize(
    "bad",
    [
        "http://x.com/a/status/1",
        "https://x.com@127.0.0.1/a/status/1",
        "https://reddit.com.evil.test/r/x",
        "https://www.bilibili.com:1234/video/BV1",
        "https://douyin.com\\@example.org/video/1",
        "https://[invalid",
        "https://v.douyin.com/../../a",
    ],
)
def test_unsupported_urls_before_io(tmp_path, bad):
    with pytest.raises(ConnectorError) as caught:
        fetch_media(tmp_path, bad, fetcher=lambda _: pytest.fail("unexpected request"))
    assert caught.value.code == "unsupported_url" and caught.value.user_action


def test_timeout_and_redirect_boundaries():
    def timeout(url):
        raise httpx.ReadTimeout("private upstream details")

    with pytest.raises(ConnectorError) as caught:
        connector_for(REDDIT).fetch(REDDIT, http_get=timeout)
    assert caught.value.code == "network_error" and "private" not in str(caught.value)
    calls = []

    def redirect(url):
        calls.append(url)
        return httpx.Response(302, headers={"location": "//127.0.0.1/private"})

    with pytest.raises(ConnectorError) as caught:
        connector_for(DY).fetch("https://v.douyin.com/short/", http_get=redirect)
    assert caught.value.code == "unsupported_url" and calls == [
        "https://v.douyin.com/short/"
    ]
    with pytest.raises(ConnectorError) as caught:
        connector_for(BILI).fetch(
            BILI,
            http_get=lambda _: {
                "data": {
                    **VIDEO,
                    "cc_subtitle": "",
                    "subtitle": {"list": [{"subtitle_url": "https://example.org/a"}]},
                }
            },
        )
    assert caught.value.code == "unsupported_url"


def test_short_links_and_transcript_hooks():
    calls = []

    def get(url):
        calls.append(url)
        if "b23.tv" in url:
            return httpx.Response(302, headers={"location": BILI + "?share=abc"})
        if "v.douyin.com" in url:
            return httpx.Response(302, headers={"location": DY})
        if "x/web-interface" in url:
            return {
                "data": {
                    **VIDEO,
                    "cc_subtitle": None,
                    "subtitle": {
                        "list": [{"subtitle_url": "//aisubtitle.hdslb.com/test"}]
                    },
                }
            }
        if "aisubtitle" in url:
            return {"body": [{"content": "First"}, {"content": "Second"}]}
        return {"aweme_detail": CLIP}

    item = connector_for(BILI).fetch(
        "https://b23.tv/abc", http_get=get, transcript_fn=lambda _: pytest.fail()
    )
    assert item.canonical_url == BILI and item.text_or_transcript == "First\nSecond"
    clip = connector_for(DY).fetch(
        "https://v.douyin.com/abc", http_get=get, transcript_fn=lambda url: "ASR " + url
    )
    assert clip.canonical_url == DY and clip.text_or_transcript == "ASR " + DY
    assert len(calls) == 5


def test_public_feeds_and_rss():
    rss = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><author><name>Ada</name></author>
    <title>News</title><link href="{REDDIT}/story"/><content>&lt;p&gt;Text&lt;/p&gt;</content>
    <published>2026-01-02T00:00:00Z</published></entry></feed>"""
    reddit = connector_for("r/ML")
    links = []

    def get_feed(url):
        links.append(url)
        return rss

    assert reddit.feed("r/ML/.rss", http_get=get_feed)[0].text_or_transcript == "Text"
    assert links == ["https://www.reddit.com/r/ML/new/.rss"]
    assert (
        reddit.feed("r/ML", http_get=lambda _: listing(POST))[0].canonical_url == REDDIT
    )
    assert (
        connector_for("@owner")
        .feed("@owner", http_get=lambda _: {"tweets": [TWEET]})[0]
        .canonical_url
        == X
    )
    timeline = {"entries": [{"type": "tweet", "content": {"tweet": TWEET}}]}
    state = json.dumps({"props": {"pageProps": {"timeline": timeline}}})
    markup = f'<html><script id="__NEXT_DATA__">{state}</script></html>'
    assert (
        connector_for(X).feed("@owner", http_get=lambda _: markup)[0].canonical_url == X
    )
    assert (
        connector_for(BILI)
        .feed("123", http_get=lambda _: {"data": {"list": {"vlist": [VIDEO]}}})[0]
        .canonical_url
        == BILI
    )
    douyin = connector_for(DY)
    assert (
        douyin.feed("@uid", http_get=lambda _: {"aweme_list": [CLIP]})[0].canonical_url
        == DY
    )
    assert (
        douyin.feed("面试", http_get=lambda _: {"data": [{"aweme_info": CLIP}]})[
            0
        ].canonical_url
        == DY
    )


def test_cross_bot_cache_refresh_ttl_redaction_and_policy(tmp_path):
    peer = tmp_path / "profiles" / "peer"
    peer.mkdir(parents=True)
    cache = MediaCache(shared_root(peer))
    first = fetch_media(
        tmp_path,
        X,
        fetcher=lambda _: replace(
            tweet(),
            author="key=leak1",
            text_or_transcript="story password=leak2",
            top_comments=["token=leak3"],
            media_urls=[IMAGE + "?sig=leak4"],
        ),
    )
    assert not first.from_cache and "leak" not in repr(first)
    assert "leak" not in repr(cache.recent()) and b"leak" not in cache.path.read_bytes()
    other = fetch_media(
        peer, "https://twitter.com/owner/status/42?s=1", fetcher=lambda _: pytest.fail()
    )
    assert other == replace(first, from_cache=True)
    assert (
        cache.get(X, datetime.fromisoformat(first.fetched_at) + timedelta(hours=24))
        is None
    )
    updated = fetch_media(peer, X, refresh=True, fetcher=lambda _: tweet("Updated"))
    assert updated.content_hash != first.content_hash and not updated.from_cache
    bp = replace(generate_blueprint("", "custom"), allowed_connectors=["reddit"])
    forge_bot(tmp_path, bp)
    with pytest.raises(ConnectorError) as caught:
        fetch_media(tmp_path / "profiles" / bp.slug, X, fetcher=lambda _: pytest.fail())
    assert caught.value.code == "policy_denied"


def test_concurrent_cache_miss(tmp_path):
    calls = []

    def get(url):
        calls.append(url)
        sleep(0.15)
        return tweet()

    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(lambda _: fetch_media(tmp_path, X, fetcher=get), range(4))
        )
    assert calls == [X] and sum(item.from_cache for item in results) == 3


def test_poll_routes_dedup_health_and_crud(tmp_path):
    root = shared_root(tmp_path)
    cache = MediaCache(root)
    broken = cache.subscribe("default", "x", "@broken")
    source = cache.subscribe("default", "x", "@owner", "Updates", ["career"])
    cache.subscribe("default", "x", "@disabled", enabled=False)
    assert cache.subscribe("default", "x", "@owner", "Updates", ["career"]) == source
    SharedCore(root).save_event(
        "Interview", "Final", NOW + timedelta(days=1), tags=["career"]
    )

    def feed(sub):
        if sub["id"] == broken["id"]:
            raise ConnectorError("auth_expired", "x", "Login required", "请重新登录")
        return [tweet(), tweet()]

    result = poll_subscriptions(tmp_path, feed_fetcher=feed, now=NOW)
    assert (
        result["checked"] == 2
        and result["new_items"] == 1
        and result["routed"]["urgent"] == 1
    )
    assert result["errors"][0]["code"] == "auth_expired"
    saved = cache.subscriptions("default")[0]
    assert (
        saved["last_error_code"] == "auth_expired"
        and saved["last_error_action"] == "请重新登录"
    )
    assert datetime.fromisoformat(saved["last_checked_at"]) == NOW
    lamp = health_lamps(tmp_path)["connectors"]
    assert lamp["status"] == "warn" and "请重新登录" in lamp["message"]
    assert (
        poll_subscriptions(tmp_path, feed_fetcher=feed, now=NOW + timedelta(hours=2))[
            "new_items"
        ]
        == 0
    )
    assert len(Center(root).items()) == 1
    item = Center(root).items()[0]
    assert (
        item["source"] == "connector:x"
        and item["tags"] == ["career"]
        and item["route"] == "urgent"
    )
    assert cache.get(X).from_cache
    poll_subscriptions(tmp_path, feed_fetcher=lambda _: [])
    assert health_lamps(tmp_path)["connectors"]["status"] == "ok"
    with pytest.raises(LookupError):
        cache.delete("other", source["id"])
    cache.delete("default", source["id"])
    assert len(cache.subscriptions()) == 2
    with cache.connect() as db:
        assert not db.execute("SELECT * FROM seen_items").fetchall()


def test_poll_normal_muted_empty_and_concurrent(tmp_path):
    root = shared_root(tmp_path)
    cache = MediaCache(root)
    cache.subscribe("default", "x", "@owner")

    def poll(_):
        return poll_subscriptions(tmp_path, feed_fetcher=lambda _: [tweet()], now=NOW)

    with ThreadPoolExecutor(3) as pool:
        assert sum(r["routed"]["inbox"] for r in pool.map(poll, range(3))) == 1
    assert (
        poll_subscriptions(
            tmp_path,
            feed_fetcher=lambda _: [replace(tweet(), text_or_transcript="")],
            now=NOW,
        )["routed"]["suppressed"]
        == 1
    )
    Center(root).configure(muted_bots=["default"])
    assert (
        poll_subscriptions(tmp_path, feed_fetcher=lambda _: [tweet("more")], now=NOW)[
            "routed"
        ]["suppressed"]
        == 1
    )
    assert len(Center(root).items()) == 1


def test_short_link_reuses_full_url_transcript(tmp_path, monkeypatch):
    from personal_plugin.connectors import transport

    calls = []

    def get(url):
        calls.append(url)
        if "b23.tv" in url:
            return httpx.Response(302, headers={"location": BILI + "?share=1"})
        return {"data": VIDEO}

    monkeypatch.setattr(transport, "_get", get)
    direct = fetch_media(tmp_path, BILI)
    for _ in range(2):
        assert fetch_media(tmp_path, "https://b23.tv/short") == replace(
            direct, from_cache=True
        )
    assert len(calls) == 2


def test_feed_does_not_erase_cached_transcript(tmp_path):
    original = fetch_media(
        tmp_path,
        BILI,
        fetcher=lambda url: connector_for(url).fetch(
            url, http_get=lambda _: {"data": VIDEO}
        ),
    )
    cache = MediaCache(shared_root(tmp_path))
    cache.subscribe("default", "bilibili", "123")
    summary = replace(original, text_or_transcript="Short description", top_comments=[])
    poll_subscriptions(tmp_path, feed_fetcher=lambda _: [summary])
    assert cache.get(BILI) == replace(original, from_cache=True)


def test_feed_malformed_data_is_not_a_successful_empty_poll(tmp_path, monkeypatch):
    from personal_plugin.connectors import transport

    cache = MediaCache(shared_root(tmp_path))
    cache.subscribe("default", "reddit", "r/ML")
    monkeypatch.setattr(transport, "_get", lambda url: [])
    result = poll_subscriptions(tmp_path)
    assert len(result["errors"]) == 1
    assert cache.subscriptions()[0]["last_error_code"] == "network_error"


def test_invalid_rss_is_not_an_empty_feed():
    for raw in ("<!DOCTYPE rss><rss/>", "<feed><entry>"):
        with pytest.raises(ConnectorError) as caught:
            connector_for("r/ML").feed("r/ML/.rss", http_get=lambda _: raw)
        assert caught.value.code == "blocked"


def test_restricted_bot_poll_and_cache_are_scoped(tmp_path):
    bp = replace(generate_blueprint("", "custom"), allowed_connectors=["reddit"])
    forge_bot(tmp_path, bp)
    cache = MediaCache(shared_root(tmp_path))
    cache.subscribe(bp.slug, "x", "@owner")
    cache.subscribe("default", "x", "@owner")
    cache.save(tweet())
    assert cache.recent(["reddit"]) == []
    summary = poll_subscriptions(
        tmp_path, bp.slug, feed_fetcher=lambda _: pytest.fail()
    )
    assert summary["checked"] == 1 and summary["errors"][0]["code"] == "policy_denied"
    assert cache.subscriptions("default")[0]["last_checked_at"] is None


def test_secondary_subtitle_or_comment_failure_degrades_gracefully():
    stub_video = {
        **VIDEO,
        "aid": 999,
        "subtitle": {"list": [{"subtitle_url": ""}]},
    }
    stub_video.pop("cc_subtitle", None)
    stub_video.pop("replies", None)

    def bili_get(url):
        if "/x/v2/reply" in url:
            return httpx.Response(429)
        return {"data": stub_video}

    item = connector_for(BILI).fetch(
        BILI, http_get=bili_get, transcript_fn=lambda _: "Fallback ASR transcript"
    )
    assert item.text_or_transcript == "Fallback ASR transcript"
    assert item.top_comments == []

    dy_clip = {**CLIP, "statistics": {"comment_count": 5}}
    dy_clip.pop("comments", None)

    def dy_get(url):
        if "/comment/list/" in url:
            return httpx.Response(403)
        return {"aweme_detail": dy_clip}

    dy_item = connector_for(DY).fetch(DY, http_get=dy_get)
    assert dy_item.external_id == CLIP["aweme_id"]
    assert dy_item.top_comments == []
