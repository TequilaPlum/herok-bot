"""Only contact explicit HTTPS origins, including every hop of a short link."""

import json
import re
from urllib.parse import urljoin, urlsplit

import httpx

from .models import ConnectorError, failure

MAX_BYTES = 4 * 1024 * 1024


def checked(url, hosts, platform):
    try:
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and parts.netloc.lower() in hosts
            and not re.search(r"[\x00-\x20\\]", url)
        ):
            return parts
    except ValueError:
        pass
    raise failure(platform, "unsupported_url")


def _get(url):
    with httpx.stream(
        "GET",
        url,
        follow_redirects=False,
        timeout=7,
        trust_env=False,
        headers={"User-Agent": "HermesPersonal/0.3"},
    ) as response:
        data = bytearray()
        if response.is_success:
            for chunk in response.iter_bytes(chunk_size=65536):
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise ValueError("Response too large")
        return httpx.Response(
            response.status_code,
            headers={"location": response.headers.get("location", "")},
            content=bytes(data),
        )


class Source:
    hosts: tuple[str, ...]
    platform: str
    description: str

    def target_url(self, target):
        return self.canonicalize(target)[0]

    def matches(self, url):
        try:
            self.canonicalize(url)
            return True
        except ConnectorError:
            return False

    def path(self, url):
        return checked(url, self.hosts, self.platform).path.rstrip("/")

    def error(self, code):
        return failure(self.platform, code)

    def _wall(self, value):
        if re.search(
            r"captcha|verifycenter|安全验证|验证码校验|访问验证", value, re.IGNORECASE
        ):
            raise self.error("blocked")
        if re.search(
            r"/(?:i/flow/)?login\b|登录后查看|请先登录|sign in to|login_required",
            value,
            re.IGNORECASE,
        ):
            raise self.error("auth_expired")

    def request(self, url, http_get=None, *, resolve=False):
        try:
            for _ in range(5):
                checked(url, self.hosts, self.platform)
                response = (http_get or _get)(url)
                if isinstance(response, (dict, list)):
                    return response
                if isinstance(response, str):
                    response = httpx.Response(200, text=response)
                status = response.status_code
                if 300 <= status < 400:
                    location = response.headers.get("location", "")
                    if not location:
                        raise self.error("blocked")
                    self._wall(location)
                    url = urljoin(url, location)
                    checked(url, self.hosts, self.platform)
                    if resolve and self.matches(url) and not self.is_short(url):
                        return self.canonicalize(url)[0]
                    continue
                if status >= 400:
                    codes = {
                        401: "auth_expired",
                        403: "auth_expired" if self.platform == "x" else "blocked",
                        404: "not_found",
                        410: "not_found",
                        429: "rate_limited",
                    }
                    raise self.error(codes.get(status, "network_error"))
                body = response.text.strip()
                if body.startswith(("{", "[")):
                    return json.loads(body)
                self._wall(body)
                if body.startswith("<"):
                    return body
                raise self.error("blocked")
            raise self.error("blocked")
        except (httpx.HTTPError, OSError, ValueError) as exc:
            raise self.error("network_error") from exc

    def is_short(self, url):
        return False

    def resolve(self, url, *, http_get=None, transcript_fn=None):
        resolved = self.request(url, http_get, resolve=True)
        if isinstance(resolved, str) and resolved.startswith("https://"):
            return resolved
        try:
            return self.parse(resolved, "", transcript_fn)
        except (
            KeyError,
            IndexError,
            AttributeError,
            TypeError,
            ValueError,
            OverflowError,
            OSError,
        ) as exc:
            raise self.error("network_error") from exc

    def fetch(self, url, *, http_get=None, transcript_fn=None):
        try:
            canonical, key = self.canonicalize(url)
            if self.is_short(canonical):
                resolved = self.resolve(
                    canonical, http_get=http_get, transcript_fn=transcript_fn
                )
                if not isinstance(resolved, str):
                    return resolved
                canonical, key = self.canonicalize(resolved)
            if not key:
                return (
                    next(iter(self.feed(canonical, http_get=http_get)), None)
                    or self._missing()
                )
            return self.detail(canonical, key, http_get, transcript_fn)
        except (
            KeyError,
            IndexError,
            AttributeError,
            TypeError,
            ValueError,
            OverflowError,
            OSError,
        ) as exc:
            raise self.error("network_error") from exc

    def _missing(self):
        raise self.error("not_found")
