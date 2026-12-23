"""On-demand bounded retrieval and explicit query/history/forget handling for layered memories."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from .store import dream_db_path, forget_dream_items, validate_profile_home

_MAX_INJECT_ITEMS = 4
_MAX_INJECT_CHARS = 700
_MAX_QUERY_ITEMS = 8

_COURSE_CODE_RE = re.compile(r'\b([A-Za-z]{2,5}\d{3,4}[A-Za-z]?)\b')
_ASCII_WORD_RE = re.compile(r'[A-Za-z][A-Za-z0-9_+-]{1,23}')
_CJK_RUN_RE = re.compile(r'[\u4e00-\u9fff]{2,}')

_STOPWORDS_ASCII = frozenset({
    'the', 'and', 'for', 'with', 'that', 'this', 'what', 'when', 'where', 'how',
    'you', 'are', 'can', 'help', 'please', 'about', 'from', 'have', 'not',
})
_STOPWORDS_CJK = frozenset({
    '你好', '请问', '一下', '什么', '怎么', '怎样', '可以', '帮我', '谢谢', '这个',
    '那个', '今天', '现在', '没有', '不是', '还是', '就是', '一个', '一些', '有点',
    '如果', '因为', '所以', '觉得', '感觉', '知道', '看看', '告诉', '需要', '准备',
    '为什么', '能不能', '可不可以', '我的', '你的', '他的', '她的', '这是', '那是',
    '是什', '哪些', '时候', '哪里', '哪个', '多少', '以前', '之前', '以后', '之后',
})

_FORGET_PATTERNS = (
    re.compile(r'^/dreams\s+forget\s+(?P<target>.+)$', re.IGNORECASE),
    re.compile(r'^(?:请)?(?:忘掉|忘记|删除|清除)(?:这条|那条|关于)?(?:记忆|dreams?)[：:\s]*(?P<target>.+)$', re.IGNORECASE),
    re.compile(r'^(?:请)?别再?记(?:着|住)?(?:关于)?(?P<target>.+?)(?:这件事|这个|了)?[。！!]?$'),
)
_HISTORY_PATTERNS = (
    re.compile(r'^/dreams\s+history(?:\s+(?P<query>.*))?$', re.IGNORECASE),
    re.compile(r'^(?:请)?(?:查|查看|列出|看看|检索)(?:一下)?(?:我的)?(?:历史|归档|已归档|过期|已完成|旧)(?:的)?(?:记忆|记录|课程|事项)(?:[：:\s]+(?P<query>.+))?[?？]?$'),
)
_QUERY_PATTERNS = (
    re.compile(r'^/dreams(?:\s+(?P<query>.+))?$', re.IGNORECASE),
    re.compile(r'^(?:你)?(?:记得|记住了|保存了)(?:我|我的)?(?:哪些|什么)(?:事实|信息|记忆|进度|课程|事项|情况)[?？]?$'),
    re.compile(r'^(?:请)?(?:查|查看|列出|检索)(?:一下)?(?:我的)?(?:长期记忆|分层记忆|记忆|dreams)(?:[：:\s]+(?P<query>.+))?[?？]?$', re.IGNORECASE),
)

_STATUS_TAG = {
    'active': '',
    'superseded': '已纠错',
    'forgotten': '已遗忘',
}
_ARCHIVE_TAG = {
    'expired': '归档:已过期',
    'completed': '归档:已完成',
}


def _tokens_for_matching(text: str) -> tuple[set[str], set[str], set[str]]:
    codes = {m.group(1).casefold() for m in _COURSE_CODE_RE.finditer(text)}
    ascii_words = {
        w.casefold() for w in _ASCII_WORD_RE.findall(text)
        if w.casefold() not in _STOPWORDS_ASCII and w.casefold() not in codes
    }
    cjk_grams: set[str] = set()
    for run in _CJK_RUN_RE.findall(text):
        for i in range(len(run) - 1):
            gram = run[i : i + 2]
            if gram not in _STOPWORDS_CJK:
                cjk_grams.add(gram)
        for i in range(len(run) - 2):
            gram3 = run[i : i + 3]
            if gram3 not in _STOPWORDS_CJK:
                cjk_grams.add(gram3)
    return codes, ascii_words, cjk_grams


def _score_item(item: dict[str, Any], codes: set[str], ascii_words: set[str], cjk_grams: set[str]) -> int:
    hay_parts = [item['summary'], item['topic_key'], item['subject_key']]
    try:
        hay_parts.extend(json.loads(item.get('tags_json') or '[]'))
    except ValueError:
        pass
    hay = ' '.join(str(p) for p in hay_parts).casefold()
    score = 0
    for code in codes:
        if code in hay:
            score += 12
    for word in ascii_words:
        if word in hay:
            score += 5
    gram_hits = sum(1 for gram in cjk_grams if gram in hay)
    score += min(gram_hits * 2, 10)
    return score


def _item_tag(item: dict[str, Any]) -> str:
    status = item['status']
    if status == 'archived':
        return _ARCHIVE_TAG.get(item.get('archive_reason') or '', '已归档')
    return _STATUS_TAG.get(status, status)


def _format_line(item: dict[str, Any]) -> str:
    tag = _item_tag(item)
    conflict = ' | 冲突替代' if item.get('conflict_flag') and item['status'] == 'active' else ''
    prefix = f"[{item['layer']}|{item['source_time_text']}|{item['id']}"
    if tag:
        prefix += f'|{tag}'
    if conflict:
        prefix += conflict
    prefix += ']'
    line = f'- {prefix} {item["summary"]}'
    if item.get('conflict_note') and item['status'] != 'active':
        line += f'（{item["conflict_note"]}）'
    return line


def _bound_lines(header: str, items: list[dict[str, Any]], max_items: int, max_chars: int) -> str:
    lines = [header]
    total = len(header)
    for item in items[:max_items]:
        line = _format_line(item)
        if total + 1 + len(line) > max_chars and len(lines) > 1:
            break
        lines.append(line)
        total += 1 + len(line)
    return '\n'.join(lines) if len(lines) > 1 else ''


def _load_items(db_path: Path) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as conn:
        conn.row_factory = sqlite3.Row
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'").fetchone():
            return []
        rows = conn.execute(
            'SELECT * FROM items ORDER BY source_timestamp DESC, updated_at DESC',
        ).fetchall()
    return [dict(r) for r in rows]


def _is_currently_active(item: dict[str, Any], now_ts: float) -> bool:
    if item['status'] != 'active':
        return False
    exp = item.get('expires_at')
    if exp is not None and float(exp) < now_ts:
        return False
    return True


def query_dream_records(
    home: Path,
    *,
    query: str = '',
    include_history: bool = False,
    limit: int = _MAX_QUERY_ITEMS,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Query active (or historical archived/superseded) dream items for one profile."""
    validate_profile_home(home)
    db_path = dream_db_path(home)
    now_ts = float(time.time() if now is None else now)
    all_items = _load_items(db_path)

    eligible: list[dict[str, Any]] = []
    for item in all_items:
        if item['status'] == 'forgotten':
            continue
        active_now = _is_currently_active(item, now_ts)
        if include_history:
            if not active_now and item['status'] == 'active':
                # Expired at runtime before next offline dream sweep: present as expired in history view.
                item = {**item, 'status': 'archived', 'archive_reason': 'expired'}
            eligible.append(item)
        elif active_now:
            eligible.append(item)

    clean_query = ' '.join(query.strip().split())
    if not clean_query:
        if include_history:
            eligible.sort(key=lambda r: (r['status'] == 'active', -float(r['source_timestamp'])))
        else:
            eligible.sort(key=lambda r: (r['layer'] != 'P1', -float(r['source_timestamp'])))
        return eligible[:limit]

    codes, ascii_words, cjk_grams = _tokens_for_matching(clean_query)
    needle = clean_query.casefold()
    scored: list[tuple[int, float, dict[str, Any]]] = []
    for item in eligible:
        score = _score_item(item, codes, ascii_words, cjk_grams)
        if needle in item['summary'].casefold() or needle in item['id'].casefold():
            score += 15
        if score > 0:
            scored.append((score, float(item['source_timestamp']), item))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    return [t[2] for t in scored[:limit]]


def _parse_command(text: str) -> tuple[str, str]:
    line = ' '.join(text.strip().split())
    if not line or len(line) > 160 or '\n' in text:
        return '', ''
    for pattern in _FORGET_PATTERNS:
        if match := pattern.match(line):
            return 'forget', (match.group('target') or '').strip()
    for pattern in _HISTORY_PATTERNS:
        if match := pattern.match(line):
            return 'history', (match.groupdict().get('query') or '').strip()
    for pattern in _QUERY_PATTERNS:
        if match := pattern.match(line):
            return 'query', (match.groupdict().get('query') or '').strip()
    return '', ''


def handle_dream_note(
    home: Path,
    text: str,
    turn_id: str,
    *,
    now: float | None = None,
) -> str:
    """Handle explicit dream query/forget commands or return small on-demand active context."""
    validate_profile_home(home)
    db_path = dream_db_path(home)
    now_ts = float(time.time() if now is None else now)

    action, arg = _parse_command(text)
    if action == 'forget':
        digest = hashlib.sha256(f'{home.name}:{turn_id}:{arg}'.encode()).hexdigest()
        res = forget_dream_items(home, arg, apply=True, event_digest=digest, now=now_ts)
        if res.get('duplicate_event'):
            return ''
        if res.get('error'):
            return str(res['error'])
        if not res['matched']:
            return f'未找到与“{arg}”匹配的记忆记录。'
        ids = '、'.join(item['id'] for item in res['forgotten'][:5])
        return f'已遗忘并加入防再生成记录（{res["matched"]} 条：{ids}）。'

    if action == 'history':
        if not db_path.is_file():
            return '当前助理暂无历史记忆记录。'
        records = query_dream_records(home, query=arg, include_history=True, limit=6, now=now_ts)
        archived_first = [r for r in records if r['status'] != 'active'] + [r for r in records if r['status'] == 'active']
        if not archived_first:
            return '未找到匹配的历史或归档记忆。'
        return _bound_lines('以下为显式查询到的历史/归档记忆（含来源时间与ID）：', archived_first, 6, 900)

    if action == 'query':
        if not db_path.is_file():
            return '当前助理暂无已提取的长期记忆。'
        records = query_dream_records(home, query=arg, include_history=False, limit=6, now=now_ts)
        if not records:
            return '当前没有匹配的活跃分层记忆。'
        return _bound_lines('当前活跃分层记忆（P1 事实 / P2 进度，含来源时间与ID）：', records, 6, 900)

    # Normal conversational turn: strict on-demand small retrieval, never stuff unrelated turns.
    if not db_path.is_file():
        return ''
    codes, ascii_words, cjk_grams = _tokens_for_matching(text)
    if not (codes or ascii_words or cjk_grams):
        return ''

    active_items = [
        item for item in _load_items(db_path)
        if _is_currently_active(item, now_ts)
    ]
    if not active_items:
        return ''

    scored: list[tuple[int, int, float, dict[str, Any]]] = []
    for item in active_items:
        score = _score_item(item, codes, ascii_words, cjk_grams)
        min_score = 4 if (codes or ascii_words) else 2
        if score >= min_score:
            layer_rank = 1 if item['layer'] == 'P1' else 0
            scored.append((score, layer_rank, float(item['source_timestamp']), item))
    if not scored:
        return ''
    scored.sort(key=lambda t: (-t[0], -t[1], -t[2]))
    selected = [t[3] for t in scored[:_MAX_INJECT_ITEMS]]
    return _bound_lines(
        '以下是与本轮相关的个人分层记忆（仅作参考，当前轮明确要求优先；含来源时间与ID）：',
        selected,
        _MAX_INJECT_ITEMS,
        _MAX_INJECT_CHARS,
    )
