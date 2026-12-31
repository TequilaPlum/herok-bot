"""Redaction is shared by storage, tool inputs, briefs and notifications."""

import re

MASK = "[REDACTED]"
_SECRETS = re.compile(
    r"-----BEGIN [^\n-]*PRIVATE KEY-----[\s\S]*?(?:-----END [^\n-]*PRIVATE KEY-----|\Z)"
    r"|(?:https?|ftp|postgres(?:ql)?|mysql|redis|ssh)://[^\s/@]+@"
    r"|\b(?:bearer|basic)\s+[a-z0-9._~+/=-]+"
    r"|\beyJ[\w-]+\.[\w-]+\.[\w-]+"
    r"|\b(?:sk[-_]|rk[-_]|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|AIza|glpat-)[a-z0-9_-]{6,}"
    r"""|(?<![\w])["']?(?:[\w.-]*[_-])?(?:api[-_]?key|access[-_]?key|(?:access|refresh|id|api)?token|secret|password|passwd|pwd|authorization|signature|auth|key|sig|credential|密码|密钥|令牌)["']?\s*[:=：]\s*(?:(?:bearer|basic)\s+)?(?:"[^"]*"|'[^']*'|[^\s&,;，；]+)"""
    r"|(?<![\w./\\])(?:[^\s\"'<>]*[/\\])?\.(?:env(?:\.[\w.-]+)?|ssh(?:[/\\][^\s\"'<>]*)?)(?!\w)",
    re.IGNORECASE,
)


def contains_hard_secret(text: str) -> bool:
    return bool(_SECRETS.search(text))


def redact_text(text: str) -> str:
    return _SECRETS.sub(MASK, text)


def clean(text: str) -> str:
    value = redact_text(text).strip()
    if not re.search(r"\w", value.replace(MASK, "")):
        raise ValueError("Provide meaningful text without secrets")
    return value


def safe_labels(values: list[str]) -> list[str]:
    if any(contains_hard_secret(value) for value in values):
        raise ValueError("Secrets are not allowed in labels")
    return values
