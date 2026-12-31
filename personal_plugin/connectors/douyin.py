"""Douyin detail/share links and public user or keyword feed payloads."""

import json
import re
from urllib.parse import quote, unquote, urlsplit

from .models import ConnectorError, media
from .transport import Source

WEB = "https://www.douyin.com"
API = WEB + "/aweme/v1/web"


class Douyin(Source):
    platform = "douyin"
    description = "抖音 · 用户主页、关键词或视频分享链接"
    hosts = (
        "www.douyin.com",
        "douyin.com",
        "v.douyin.com",
        "www.iesdouyin.com",
        "iesdouyin.com",
    )

    def is_short(self, url):
        return urlsplit(url).hostname == "v.douyin.com"

    def canonicalize(self, url):
        path = self.path(url)
        if self.is_short(url) and re.fullmatch(r"/[\w-]+", path):
            return "https://v.douyin.com" + path + "/", path[1:]
        if m := re.fullmatch(r"/(?:share/)?video/(\d+)", path):
            return f"{WEB}/video/{m[1]}", m[1]
        if re.fullmatch(r"/user/[\w-]+|/search/[^/]+", path):
            return WEB + path, ""
        raise self.error("unsupported_url")

    def target_url(self, target):
        if "://" in target:
            return self.canonicalize(target)[0]
        if target.startswith("@"):
            return self.canonicalize(WEB + "/user/" + target[1:])[0]
        return WEB + "/search/" + quote(target, safe="")

    def data(self, result):
        if isinstance(result, str):
            match = re.search(
                r'<script[^>]+id=["\']RENDER_DATA["\'][^>]*>(.*?)</script>',
                result,
                re.DOTALL,
            )
            if not match:
                raise self.error("blocked")
            result = json.loads(unquote(match[1]))
        if result.get("login_required") or result.get("status_code") in (8, 401):
            raise self.error("auth_expired")
        if result.get("captcha") or result.get("status_code"):
            self._wall(result.get("status_msg", ""))
            raise self.error("blocked")
        return result

    def parse(self, result, url, transcript_fn=None):
        data = self.data(result)
        info = data.get("aweme_detail", data)
        if not info or not info.get("aweme_id"):
            raise self.error("not_found")
        key = str(info["aweme_id"])
        canonical, _ = self.canonicalize(f"{WEB}/video/{key}")
        if url and url != canonical:
            raise self.error("not_found")
        video = info.get("video") or {}
        links = (video.get("play_addr") or {}).get("url_list", [])
        comments = data.get("comments") or info.get("comments") or []
        text = info.get("subtitle") or info.get("transcript") or ""
        if isinstance(text, list):
            text = "\n".join(line["text"] for line in text)
        text = (
            text
            or (transcript_fn(canonical) if transcript_fn else "")
            or info.get("desc")
        )
        return media(
            self.platform,
            canonical,
            key,
            (info.get("author") or {}).get("nickname"),
            info.get("desc") or info.get("title"),
            info.get("create_time"),
            text,
            [r if isinstance(r, str) else r["text"] for r in comments],
            links,
        )

    def detail(self, url, key, http_get, transcript_fn):
        result = self.data(
            self.request(f"{API}/aweme/detail/?aweme_id={key}", http_get)
        )
        info = result.get("aweme_detail") or result
        if (
            info.get("statistics", {}).get("comment_count")
            and "comments" not in info
            and "comments" not in result
        ):
            try:
                thread = self.data(
                    self.request(f"{API}/comment/list/?aweme_id={key}&count=10", http_get)
                )
                result = {**result, "comments": thread.get("comments") or []}
            except ConnectorError as exc:
                if exc.code == "unsupported_url":
                    raise
                result = {**result, "comments": []}
        return self.parse(result, url, transcript_fn)

    def feed(self, target, *, http_get=None):
        url = self.target_url(target)
        _, key = self.canonicalize(url)
        if key:
            return [self.fetch(url, http_get=http_get)]
        value = url.rsplit("/", 1)[1]
        if "/user/" in url:
            data = self.data(
                self.request(
                    f"{API}/aweme/post/?sec_user_id={value}&count=20", http_get
                )
            )
            rows = data["aweme_list"]
        else:
            data = self.data(
                self.request(
                    f"{API}/general/search/single/?keyword={value}&count=20", http_get
                )
            )
            rows = [row["aweme_info"] for row in data["data"] if "aweme_info" in row]
        return [self.parse(row, "") for row in rows]
