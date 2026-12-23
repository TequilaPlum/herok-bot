"""Hygiene filters for Hermes state.db user messages: strip tools, attachments, synthetic inputs, and raw secrets."""

from __future__ import annotations

import json
import re

_MAX_CONTENT_CHARS = 4096
_JSON_PREFIX = '\x00json:'

_SYNTHETIC_PREFIXES = (
    '[cronjob',
    'cronjob response:',
    '[silent]',
    'no_reply',
    '[no_reply]',
    '[静默]',
    '[沉默]',
    '[审核]',
    '[system',
    '[heartbeat',
    '<system-reminder>',
    '<!-- personal-assistant:',
    '[internal notification',
    '[async delegation',
    '[process complete',
    '私人助理对话：',
    '以下是与本轮相关的个人记忆摘要',
)

_SYNTHETIC_WHOLE = frozenset({
    'silent',
    'no_reply',
    'no reply',
    '静默',
    '沉默',
    '审核',
})

_FENCED_CODE_RE = re.compile(r'```[\s\S]*?```')
_MEDIA_LINE_RE = re.compile(r'(?im)^\s*MEDIA:\s*\S+.*$')
_ATTACHMENT_TAG_RE = re.compile(r'\[(?:Attached|Attachment|File|Image|Audio)[^\]]*\]|<attachment[^>]*>.*?</attachment>', re.IGNORECASE | re.DOTALL)
_DATA_URI_RE = re.compile(r'data:[a-z0-9.+-]+/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]{16,}', re.IGNORECASE)

# Patterns indicating raw credentials, keys, tokens, or sensitive personal identifiers.
_SENSITIVE_PATTERNS = (
    re.compile(r'\bsk-[A-Za-z0-9_-]{12,}'),
    re.compile(r'\bgh[pousr]_[A-Za-z0-9_]{12,}'),
    re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{10,}'),
    re.compile(r'\bAIza[0-9A-Za-z_-]{20,}'),
    re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
    re.compile(r'\bBearer\s+[A-Za-z0-9._-]{16,}', re.IGNORECASE),
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    re.compile(r'https?://[^/\s:@]+:[^/\s@]+@', re.IGNORECASE),
    re.compile(r'[?&](?:token|api_key|key|secret|sig|signature|password|passwd|auth)=[^&\s]{6,}', re.IGNORECASE),
    re.compile(r'\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|private[_-]?key)\s*[:=]\s*\S{4,}', re.IGNORECASE),
    re.compile(r'(?:密码|口令|密钥|私钥|验证码|支付密码|银行卡密码|PIN码?|令牌|秘钥)\s*(?:是|为|[:：=])\s*\S{2,}'),
    re.compile(r'\b\d{17}[\dXx]\b'),
    re.compile(r'\b\d{16,19}\b'),
)


def extract_plain_user_text(raw_content: str | None) -> str:
    """Extract clean human-authored text from a Hermes message row, dropping code/media/attachments."""
    if not isinstance(raw_content, str) or not raw_content:
        return ''
    text = raw_content
    text = text.removeprefix(_JSON_PREFIX)
    stripped = text.lstrip()
    if stripped.startswith('['):
        try:
            parsed = json.loads(stripped)
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            parts = [
                block.get('text', '')
                for block in parsed
                if isinstance(block, dict) and block.get('type') == 'text' and isinstance(block.get('text'), str)
            ]
            text = '\n'.join(parts)
    if len(text) > _MAX_CONTENT_CHARS:
        text = text[:_MAX_CONTENT_CHARS]
    text = _FENCED_CODE_RE.sub(' ', text)
    text = _MEDIA_LINE_RE.sub(' ', text)
    text = _ATTACHMENT_TAG_RE.sub(' ', text)
    text = _DATA_URI_RE.sub(' ', text)
    return text.strip()


def is_synthetic_message(
    role: str,
    content: str,
    display_kind: str | None,
    compressed_summary: int | bool,
    tool_call_id: str | None = None,
    tool_name: str | None = None,
) -> bool:
    """Return True if a row is non-human, compacted summary, machinery notification, or synthetic input."""
    if role != 'user':
        return True
    if compressed_summary:
        return True
    if display_kind is not None and str(display_kind).strip() != '':
        return True
    if tool_call_id or tool_name:
        return True
    norm = ' '.join(content.strip().split()).casefold()
    if not norm:
        return True
    if norm in _SYNTHETIC_WHOLE:
        return True
    return any(norm.startswith(prefix) for prefix in _SYNTHETIC_PREFIXES)


def has_sensitive_content(text: str) -> bool:
    """Return True when a clause appears to carry raw credentials, tokens, or regulated IDs."""
    return any(pattern.search(text) for pattern in _SENSITIVE_PATTERNS)


def redact_for_excerpt(text: str, max_chars: int = 120) -> str:
    """Build a bounded, URL-query-stripped provenance excerpt (never returns sensitive raw text)."""
    cleaned = ' '.join(text.split())
    cleaned = re.sub(r'(https?://\S+?)\?\S+', r'\1?...', cleaned)
    if len(cleaned) > max_chars:
        return cleaned[: max_chars - 1].rstrip() + '…'
    return cleaned
