"""Reddit listings, nested comment threads and Atom/RSS feeds."""

import re
from html import unescape

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .models import media
from .transport import Source


def children(listing):
    if isinstance(listing, dict):
        for child in listing["data"]["children"]:
            yield child["data"]


def replies(tree):
    stack = list(reversed(list(children(tree))))
    while stack:
        comment = stack.pop()
        if text := comment.get("body"):
            yield text
        stack.extend(reversed(list(children(comment.get("replies")))))


class Reddit(Source):
    platform = "reddit"
    description = "Reddit · r/MachineLearning 或帖子链接"
    hosts = ("www.reddit.com", "reddit.com", "old.reddit.com", "new.reddit.com")

    def canonicalize(self, url):
        path = "/" + url if url.startswith("r/") else self.path(url)
        rss = path.endswith("/.rss") or path.endswith("/new/.rss")
        path = path.removesuffix("/new/.rss").removesuffix("/.rss")
        match = re.fullmatch(
            r"/r/([\w]+)(?:/comments/([a-zA-Z0-9]+)(?:/.*)?)?", path, re.ASCII
        )
        if not match:
            raise self.error("unsupported_url")
        sub, key = match.groups()
        if rss and key:
            raise self.error("unsupported_url")
        suffix = f"/comments/{key}" if key else ("/new/.rss" if rss else "")
        return f"https://www.reddit.com/r/{sub}" + suffix, key or ""

    def parse(self, post, comments=()):
        key = post["id"]
        url, _ = self.canonicalize(f"r/{post['subreddit']}/comments/{key}")
        urls = [post.get("url_overridden_by_dest") or post.get("url")]
        video = (post.get("media") or {}).get("reddit_video") or {}
        urls.append(video.get("fallback_url"))
        for image in (post.get("media_metadata") or {}).values():
            urls.append(unescape(image.get("s", {}).get("u", "")))
        return media(
            self.platform,
            url,
            key,
            post.get("author"),
            post["title"],
            post.get("created_utc"),
            post.get("selftext") or "",
            comments,
            urls,
        )

    def detail(self, url, key, http_get, transcript_fn):
        result = self.request(url + ".json?sort=top&limit=10&raw_json=1", http_get)
        if isinstance(result, str):
            return next(self.rss(result), None) or self._missing()
        post = next(children(result[0]), None)
        if not post or post["id"] != key:
            raise self.error("not_found")
        return self.parse(post, replies(result[1]))

    def rss(self, raw):
        try:
            root = ElementTree.fromstring(raw, forbid_dtd=True)
        except (ElementTree.ParseError, DefusedXmlException) as exc:
            raise self.error("blocked") from exc
        if root.tag.split("}")[-1] not in ("feed", "rss"):
            raise self.error("blocked")
        for entry in root.findall("{*}entry") + root.findall("./channel/item"):
            link = entry.find("{*}link")
            url, key = self.canonicalize(link.get("href") or link.text)
            text = entry.findtext("{*}content") or entry.findtext("description") or ""
            yield media(
                self.platform,
                url,
                key,
                entry.findtext("{*}author/{*}name") or entry.findtext("author"),
                entry.findtext("{*}title"),
                entry.findtext("{*}published") or entry.findtext("pubDate"),
                unescape(re.sub("<[^>]*>", "", text)).strip(),
                [],
                [],
            )

    def feed(self, target, *, http_get=None):
        url, key = self.canonicalize(target)
        if key:
            return [self.fetch(url, http_get=http_get)]
        endpoint = (
            url if url.endswith("/.rss") else url + "/new.json?limit=25&raw_json=1"
        )
        data = self.request(endpoint, http_get)
        if isinstance(data, str):
            return list(self.rss(data))
        if not isinstance(data, dict) or not isinstance(
            data.get("data", {}).get("children"), list
        ):
            raise self.error("network_error")
        return [self.parse(post) for post in children(data)]
