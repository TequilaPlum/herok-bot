"""X syndication detail and timeline responses from a session-aware HTTP adapter."""

import json
import re

from .models import media
from .transport import Source


class X(Source):
    platform = "x"
    description = "X · @用户名或帖子链接"
    hosts = (
        "x.com",
        "www.x.com",
        "twitter.com",
        "www.twitter.com",
        "mobile.twitter.com",
        "cdn.syndication.twimg.com",
        "syndication.twitter.com",
    )

    def canonicalize(self, url):
        path = "/" + url[1:] if url.startswith("@") else self.path(url)
        match = re.fullmatch(
            r"/([a-zA-Z0-9_]{1,15})(?:/status/(\d+)(?:/(?:photo|video)/\d+)?)?", path
        )
        if not match:
            raise self.error("unsupported_url")
        user, key = match.groups()
        return f"https://x.com/{user.lower()}" + (
            f"/status/{key}" if key else ""
        ), key or ""

    def parse(self, tweet, url="", transcript_fn=None):
        if not isinstance(tweet, dict):
            raise self.error("auth_expired")
        if tweet.get("login_required") or tweet.get("errors"):
            raise self.error("auth_expired")
        tweet = tweet.get("data", tweet)
        user = tweet.get("user") or {}
        key = tweet.get("id_str") or tweet.get("id")
        text = tweet.get("full_text") or tweet.get("text") or ""
        quote = tweet.get("quoted_tweet") or {}
        if quote.get("text"):
            text += "\n" + quote["text"]
        if not url and key:
            url, _ = self.canonicalize(
                f"https://x.com/{user['screen_name']}/status/{key}"
            )
        urls = [p.get("url") for p in tweet.get("photos", [])]
        for p in tweet.get("mediaDetails") or tweet.get("entities", {}).get(
            "media", []
        ):
            urls.append(p.get("media_url_https"))
        return media(
            self.platform,
            url,
            key,
            user.get("name") or user.get("screen_name") or tweet.get("author_id"),
            tweet.get("title") or text[:100],
            tweet.get("created_at"),
            text,
            [r.get("text") for r in tweet.get("replies", [])],
            urls,
        )

    def detail(self, url, key, http_get, transcript_fn):
        data = self.request(
            f"https://cdn.syndication.twimg.com/tweet-result?id={key}&lang=en", http_get
        )
        item = self.parse(data, url)
        if item.external_id != key:
            raise self.error("not_found")
        return item

    def feed(self, target, *, http_get=None):
        url, key = self.canonicalize(target)
        if key:
            return [self.fetch(url, http_get=http_get)]
        handle = url.rsplit("/", 1)[1]
        data = self.request(
            f"https://syndication.twitter.com/srv/timeline-profile/screen-name/{handle}",
            http_get,
        )
        if isinstance(data, str):
            state = re.search(
                r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', data, re.DOTALL
            )
            if not state:
                raise self.error("blocked")
            entries = json.loads(state[1])["props"]["pageProps"]["timeline"]["entries"]
            data = {
                "tweets": [
                    entry["content"]["tweet"]
                    for entry in entries
                    if entry.get("type") == "tweet"
                ]
            }
        if (
            not isinstance(data, dict)
            or data.get("errors")
            or data.get("login_required")
        ):
            raise self.error("auth_expired")
        rows = data.get("tweets", data.get("data"))
        if not isinstance(rows, list):
            raise self.error("blocked")
        return [self.parse({"user": {"screen_name": handle}, **row}) for row in rows]
