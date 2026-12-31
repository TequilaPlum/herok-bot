"""Bilibili view metadata, public CC tracks, hot replies and UP space listings."""

import re
from urllib.parse import urlsplit

from .models import ConnectorError, media
from .transport import Source

API = "https://api.bilibili.com"


class Bilibili(Source):
    platform = "bilibili"
    description = "哔哩哔哩 · BV 号、UP 主 UID 或视频链接"
    hosts = (
        "bilibili.com",
        "www.bilibili.com",
        "m.bilibili.com",
        "b23.tv",
        "space.bilibili.com",
        "api.bilibili.com",
        "i0.hdslb.com",
        "aisubtitle.hdslb.com",
        "subtitle.bilibili.com",
    )

    def is_short(self, url):
        return urlsplit(url).hostname == "b23.tv"

    def canonicalize(self, url):
        if url.isascii() and url.isdigit():
            return f"https://space.bilibili.com/{url}", ""
        path = "/video/" + url if url.startswith("BV") else self.path(url)
        if self.is_short(url) and re.fullmatch(r"/[\w-]+", path):
            return "https://b23.tv" + path, path[1:]
        if urlsplit(url).hostname == "space.bilibili.com" and (
            m := re.fullmatch(r"/(\d+)(?:/video)?", path)
        ):
            return f"https://space.bilibili.com/{m[1]}", ""
        if m := re.fullmatch(r"/video/(BV[a-zA-Z0-9]+)", path):
            return f"https://www.bilibili.com/video/{m[1]}", m[1]
        raise self.error("unsupported_url")

    def data(self, url, get):
        result = self.request(url, get)
        if not isinstance(result, dict):
            raise self.error("blocked")
        if code := result.get("code"):
            raise self.error(
                {
                    -101: "auth_expired",
                    -404: "not_found",
                    -412: "blocked",
                    -352: "blocked",
                    -509: "rate_limited",
                }.get(code, "network_error")
            )
        return result.get("data", result)

    def parse(self, result, url, transcript_fn=None):
        info = result.get("data", result)
        key = info["bvid"]
        canonical, _ = self.canonicalize(key)
        if url and url != canonical:
            raise self.error("not_found")
        cc = info.get("cc_subtitle") or ""
        if isinstance(cc, dict):
            cc = cc.get("body", [])
        if isinstance(cc, list):
            cc = "\n".join(line["content"] for line in cc)
        text = (
            cc
            or (transcript_fn(canonical) if transcript_fn else "")
            or info.get("desc")
            or info.get("description")
        )
        replies = info.get("replies") or info.get("top_comments") or []
        return media(
            self.platform,
            canonical,
            key,
            (info.get("owner") or {}).get("name") or info.get("author"),
            info["title"],
            info.get("pubdate") or info.get("created"),
            text,
            [r if isinstance(r, str) else r["content"]["message"] for r in replies],
            [info.get("pic")],
        )

    def detail(self, url, key, http_get, transcript_fn):
        info = dict(self.data(f"{API}/x/web-interface/view?bvid={key}", http_get) or {})
        if not info:
            raise self.error("not_found")
        tracks = (info.get("subtitle") or {}).get("list") or []
        if tracks and not info.get("cc_subtitle"):
            link = (tracks[0].get("subtitle_url") or "").strip()
            if link:
                try:
                    info["cc_subtitle"] = self.request(
                        "https:" + link if link.startswith("//") else link, http_get
                    )
                except ConnectorError as exc:
                    if exc.code == "unsupported_url":
                        raise
        if info.get("aid") and "replies" not in info and "top_comments" not in info:
            try:
                thread = (
                    self.data(
                        f"{API}/x/v2/reply?type=1&oid={info['aid']}&sort=2&ps=10", http_get
                    )
                    or {}
                )
                info["replies"] = thread.get("hots") or thread.get("replies")
            except ConnectorError as exc:
                if exc.code == "unsupported_url":
                    raise
                info["replies"] = []
        return self.parse(info, url, transcript_fn)

    def feed(self, target, *, http_get=None):
        url, key = self.canonicalize(target)
        if key:
            return [self.fetch(url, http_get=http_get)]
        mid = url.rsplit("/", 1)[1]
        data = self.data(
            f"{API}/x/space/arc/search?mid={mid}&ps=25&order=pubdate", http_get
        )
        return [self.parse(row, "") for row in data["list"]["vlist"]]
