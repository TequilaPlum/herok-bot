"""Platform-independent tool, HTTP and cache contracts."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal, Protocol

from ..redact import redact_text
from ..storage import fingerprint, stamp

Platform = Literal["x", "reddit", "bilibili", "douyin"]
ConnectorErrorCode = Literal[
    "auth_expired",
    "rate_limited",
    "blocked",
    "network_error",
    "not_found",
    "unsupported_url",
    "policy_denied",
]
HttpGet = Callable[[str], object]
Transcript = Callable[[str], str]


@dataclass(frozen=True)
class MediaItem:
    platform: Platform
    external_id: str
    author: str
    title: str
    published_at: str
    text_or_transcript: str
    top_comments: list[str]
    media_urls: list[str]
    canonical_url: str
    content_hash: str
    fetched_at: str
    from_cache: bool = False


class ConnectorError(Exception):
    def __init__(
        self,
        code: ConnectorErrorCode,
        platform: str,
        message: str,
        user_action: str,
        retryable=False,
    ):
        super().__init__(message)
        self.code, self.platform = code, platform
        self.message, self.user_action, self.retryable = message, user_action, retryable

    def detail(self):
        return dict(
            code=self.code,
            platform=self.platform,
            detail=redact_text(self.message),
            user_action=redact_text(self.user_action),
            retryable=self.retryable,
        )


class MediaConnector(Protocol):
    platform: Platform
    description: str

    def is_short(self, url: str) -> bool: ...
    def resolve(
        self,
        url: str,
        *,
        http_get: HttpGet | None = None,
        transcript_fn: Transcript | None = None,
    ) -> str | MediaItem: ...
    def target_url(self, target: str) -> str: ...
    def matches(self, url: str) -> bool: ...
    def canonicalize(self, url: str) -> tuple[str, str]: ...
    def fetch(
        self,
        url: str,
        *,
        http_get: HttpGet | None = None,
        transcript_fn: Transcript | None = None,
    ) -> MediaItem: ...
    def feed(
        self, target: str, *, http_get: HttpGet | None = None
    ) -> Iterable[MediaItem]: ...


_HINTS = {
    "auth_expired": ("需要登录", "请在共享浏览器中重新登录后重试"),
    "blocked": ("平台限制访问", "请在共享浏览器中完成验证后重试"),
    "network_error": ("信息源暂时不可用", "请检查网络或稍后重试"),
    "rate_limited": ("请求过于频繁", "请稍后重试，或降低检查频率"),
    "not_found": ("内容不存在或已删除", "请检查链接或订阅目标"),
    "unsupported_url": (
        "不支持此链接或订阅目标",
        "请使用 X、Reddit、哔哩哔哩或抖音的公开链接",
    ),
    "policy_denied": ("当前助理未启用此平台", "请在助理蓝图中允许该信息源"),
}


def failure(platform: str, code: ConnectorErrorCode) -> ConnectorError:
    message, hint = _HINTS[code]
    if platform == "x" and code == "auth_expired":
        hint = "X 登录态已过期，请在共享浏览器中重新登录后重试"
    if platform == "douyin" and code in ("blocked", "auth_expired"):
        hint = "抖音触发风控或登录校验，请在共享浏览器完成验证后重试"
    return ConnectorError(
        code, platform, message, hint, code in ("network_error", "rate_limited")
    )


def sanitized(item: MediaItem) -> MediaItem:
    text = redact_text(item.text_or_transcript)
    title = redact_text(item.title)[:500]
    # Replies, playback URLs and timestamps change independently of the post.
    return replace(
        item,
        title=title,
        text_or_transcript=text,
        author=redact_text(item.author)[:200],
        published_at=redact_text(item.published_at),
        external_id=redact_text(item.external_id),
        canonical_url=redact_text(item.canonical_url),
        top_comments=[redact_text(c)[:1000] for c in item.top_comments[:10] if c],
        media_urls=[
            redact_text(u) for u in item.media_urls[:20] if u.startswith("https://")
        ],
        content_hash=fingerprint(item.platform, item.external_id, title, text),
        from_cache=False,
    )


def media(platform, url, key, author, title, published, text, comments, urls):
    if not key or not (title or text):
        raise failure(platform, "not_found")
    if isinstance(published, (int, float)):
        published = stamp(datetime.fromtimestamp(published, UTC))
    return sanitized(
        MediaItem(
            platform,
            str(key),
            str(author or ""),
            title or text[:100],
            str(published or ""),
            text or "",
            list(comments),
            list(filter(None, urls)),
            url,
            "",
            stamp(),
        )
    )
