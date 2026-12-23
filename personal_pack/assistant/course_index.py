"""Timeliness index and per-turn facts for study-assistant course states."""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import logging
import os
import re
import stat
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from itertools import islice
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

HKT = timezone(timedelta(hours=8))
INDEX_SCHEMA_VERSION = 2
_INDEX_FILE = 'course-index.json'
_PREV_INDEX_FILE = 'course-index.prev.json'
_MAX_COURSES = 120
_MAX_STATE_BYTES = 512 * 1024

_COURSE_CODE_RE = re.compile(r'[A-Za-z0-9_-]{1,24}')
_KEY_DATE_RE = re.compile(r'(?:^|[_-])(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?:$|[_-])')
_ISO_DATETIME_TZ_RE = re.compile(
    r'(?<!\d)(20\d{2}-\d{2}-\d{2}[Tt]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:[Zz]|[+-](?:0\d|1[0-4]):?[0-5]\d))',
)
_ISO_DATE_RE = re.compile(r'(?<!\d)(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)')
_ZH_DATE_RE = re.compile(r'(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?')
_COMPACT_DATE_RE = re.compile(r'\b(20\d{2})(\d{2})(\d{2})\b')
_DMY_DATE_RE = re.compile(
    r'\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*,?\s+(20\d{2})\b',
    re.IGNORECASE,
)
_MDY_DATE_RE = re.compile(
    r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b',
    re.IGNORECASE,
)
_MONTHS = {
    'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
    'jul': 7, 'aug': 8, 'sep': 9, 'sept': 9, 'oct': 10, 'nov': 11, 'dec': 12,
}

_EXAM_KEY_RE = re.compile(r'(?:^|[._-])(?:final_exam|final|exams?|assessments?)(?:$|[._-]|\d)', re.IGNORECASE)
_STUDY_MATERIAL_KEY_RE = re.compile(
    r'(?:mock|practice|sample|paper|map|tip|error|card|question|topic|drill|template|rubric|cheatsheet|formula)',
    re.IGNORECASE,
)
_COURSEWORK_FINAL_RE = re.compile(
    r'\bfinal[\s_-]+(?:project|report|draft|submission|presentation|essay|assignment|deliverable|homework|score|grade|mark)s?\b'
    r'|期末(?:报告|大作业|作业|论文|项目|汇报|展示|成绩|总评|得分)',
    re.IGNORECASE,
)
_EXPLICIT_FINAL_RE = re.compile(
    r'(?:^|(?<![A-Za-z]))final(?:(?![A-Za-z])|$)|期末(?:考(?:试)?|笔试|统考|大考)?',
    re.IGNORECASE,
)
_NON_FINAL_RE = re.compile(
    r'\b(?:end[\s_-]*term|end[\s_-]*of[\s_-]*term|mid[\s_-]*term|quiz(?:zes)?|in[\s_-]*class|class[\s_-]+test'
    r'|lab[\s_-]+test|mini[\s_-]*test|test[\s_-]*[1-9]|mock|practice)\b'
    r'|期中|结课测|随堂|小测|测验|阶段考|阶段测|模拟考?',
    re.IGNORECASE,
)
_NO_FINAL_RE = re.compile(
    r'\b(?:no[\s_-]+final|without[\s_-]+final|100%\s*coursework|coursework[\s_-]+only|none[\s_-]+final)\b'
    r'|无期末|没有期末|不设期末|不考期末|无笔试期末',
    re.IGNORECASE,
)
_CANCELLED_RE = re.compile(r'\bcancell?ed\b|已?取消', re.IGNORECASE)
_TBD_RE = re.compile(r'\b(?:tbd|tba|unscheduled|unknown)\b|待定|未定|未出|未知|待公布', re.IGNORECASE)
_UNCONFIRMED_RE = re.compile(
    r'\b(?:unconfirmed|unverified|not\s+confirmed|not\s+verified|tentative|rumou?r|guessed?|pending\s+confirmation)\b'
    r'|未确认|待确认|未核实|待核实|暂定|网传|猜测',
    re.IGNORECASE,
)
_CONFIRMED_RE = re.compile(r'\b(?:confirmed|verified|official)\b|已确认|已核实|确认无误', re.IGNORECASE)
_DONE_NEG_RE = re.compile(
    r'\b(?:not[\s_-]+(?:done|completed|finished|taken|yet)|uncompleted|unfinished|upcoming|scheduled|pending'
    r'|followed\s+by|later|next|tbd|tba)\b'
    r'|未考|没考|待考|尚未(?:完成|考)|未完成|后续|接下来|之后|将来|另设|另有'
    r'|待\s*(?:AIMS|Canvas|公布|确认|核实|核对|定|查|出|通知)',
    re.IGNORECASE,
)
_DONE_POS_RE = re.compile(
    r'\b(?:completed|finished|done|taken|attended|sat)\b|已完成|已考完|已考|考完了',
    re.IGNORECASE,
)
_EXAM_SUBJECT_DONE_RE = re.compile(
    r'\b(?:final(?:\s+exam(?:ination)?)?|exam(?:ination)?)\s+(?:is\s+|has\s+been\s+|already\s+|was\s+)?'
    r'(?:completed|finished|done|taken|attended|sat)\b'
    r'|(?:期末(?:考(?:试)?)?|考试)(?:已经|已)(?:完成|考完|结束|考过)'
    r'|(?:已完成|已考完|考完了)(?:期末(?:考(?:试)?)?|考试)',
    re.IGNORECASE,
)
_DONE_KEY_RE = re.compile(r'(?:^|[._-])(?:done|completed|finished)(?:$|[._-]|\d)', re.IGNORECASE)
_FINAL_DONE_KEY_RE = re.compile(r'final[._-]*(?:exam[._-]*)?(?:done|completed|finished)', re.IGNORECASE)
_SCHEDULE_ONLY_KEY_RE = re.compile(r'(?:confirmed|venue|slot|next|date|schedule)', re.IGNORECASE)

_WEEKDAY_PREFIX = (
    r'(?:[\s,，]*(?:[\(（]\s*(?:(?:周|星期)[一二三四五六日天]|'
    r'(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?)\s*[\)）]'
    r'|(?:周|星期)[一二三四五六日天]'
    r'|\b(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?))?'
)
_CLOCK_NEAR_RE = re.compile(
    rf'^{_WEEKDAY_PREFIX}\s*(?:at\s+|@|\(|（|,|，)?\s*(?:[01]?\d|2[0-3]):[0-5]\d\b',
    re.IGNORECASE,
)
_WEEKDAY_NEAR_RE = re.compile(
    r'^\s*[\(（]?\s*(?:(?:周|星期)[一二三四五六日天]|\b(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day)?\b)',
    re.IGNORECASE,
)
_RESCHEDULE_BEFORE_RE = re.compile(
    r'(?:rescheduled|moved|changed|postponed|shifted)\s+(?:to|for)\s*[:：]?\s*$'
    r'|(?:改期至|改为|改到|顺延至|推迟至|推迟到|调整为|调整至)\s*[:：]?\s*$',
    re.IGNORECASE,
)
_EXAM_CUE_BEFORE_RE = re.compile(
    r'(?:final(?:\s+exam(?:ination)?)?|exam(?:\s+date|\s+on|\s+slot)?|date|slot|scheduled(?:\s+for|\s+on)?'
    r'|期末(?:考(?:试)?)?|考试(?:日期|时间)?|定于)\s*[=:：]?\s*$',
    re.IGNORECASE,
)
_VERIFY_CUE_BEFORE_RE = re.compile(
    r'(?:(?:confirmed|verified|checked|updated|recorded|synced|provided|as\s+of)(?:\s+(?:by\s+\w+|on|at|date))?'
    r'|资料依据|数据来源|来源|依据|用户|截图|按|据)\s*[:：]?\s*(?:用户\s*)?$',
    re.IGNORECASE,
)
_VERIFY_CUE_AFTER_RE = re.compile(
    r'^\s*(?:核对|核实|确认|查询|查证|核查|更新|记录|提供|截图|查\s*AIMS|看\s*AIMS)',
    re.IGNORECASE,
)

_EXPLICIT_PENDING_KEY_RE = re.compile(
    r'^(?:unsubmitted(?:_(?:assignments?|homework|reports?|projects?|deliverables?|items?|work|submissions?))?'
    r'|missing_submissions?'
    r'|pending_(?:submissions?|assignments?|deliverables?|coursework|homework|reports?|projects?)'
    r'|overdue_(?:submissions?|assignments?|homework|reports?|projects?|deliverables?)'
    r'|open_assignments?)$',
    re.IGNORECASE,
)
_GENERIC_TASK_KEY_RE = re.compile(
    r'^(?:pending|pending_(?:tasks?|items?|work|ddl|deadlines?)|todos?|tasks?|action_items?'
    r'|open_tasks?|remaining_tasks?|upcoming_(?:deadlines?|ddl)|deadlines?|ddl)$',
    re.IGNORECASE,
)
_COURSEWORK_CONTAINER_KEY_RE = re.compile(
    r'^(?:assignments?|coursework|deliverables?|submissions?|projects?|reports?|homework|labs?|group_learning)$',
    re.IGNORECASE,
)
_COURSEWORK_STATUS_KEY_RE = re.compile(
    r'^(?:coursework_status|submission_status|assignment_status|ddl_status|homework_status|task_status)$',
    re.IGNORECASE,
)
_STUDY_TOPIC_KEY_RE = re.compile(
    r'(?:topic|chapter|lecture|concept|card|question|review|knowledge|point|formula|slide)',
    re.IGNORECASE,
)
_TASK_DONE_STATES = frozenset({
    'submitted', 'graded', 'done', 'completed', 'finished', 'closed', 'cancelled', 'canceled',
    'dropped', 'exempt', 'excused', 'pending_review', 'complete', 'pass', 'passed',
    '已交', '已提交', '已完成', '已出分', '已批改', '免交', '取消',
})
_EXPLICIT_UNSUBMITTED_STATES = frozenset({
    'unsubmitted', 'not_submitted', 'not submitted', 'pending_submission', 'to_submit',
    'missing', 'missing_submission', 'overdue', 'late_unsubmitted',
    '未交', '未提交', '待交', '待提交', '缺交', '逾期未交', '尚未提交', '草稿待提交', '待确认提交',
})
_COURSEWORK_PENDING_STATES = _EXPLICIT_UNSUBMITTED_STATES | frozenset({
    'pending', 'todo', 'draft', 'in_progress', 'in progress', 'open', 'incomplete', '草稿', '未发',
})
_NO_PENDING_TEXT_RE = re.compile(
    r'\b(?:none|nil|null|n/a|all\s+submitted|nothing\s+(?:pending|due|unsubmitted)|no\s+(?:pending|unsubmitted)'
    r'|0\s+(?:unsubmitted|pending))\b'
    r'|无未交|没有未交|均已交|全部已交|全部提交|无待交|无待办|^无$|^0$',
    re.IGNORECASE,
)
_HAS_UNSUBMITTED_TEXT_RE = re.compile(
    r'\b(?:unsubmitted|not\s+(?:yet\s+)?submitted|yet\s+to\s+submit|to\s+be\s+submitted'
    r'|need(?:s)?\s+to\s+submit|must\s+submit|missing\s+submission|pending\s+submission)\b'
    r'|未交|未提交|待交|待提交|缺交|尚未提交|还没交|还未交|未上传提交|草稿待提交|待确认提交',
    re.IGNORECASE,
)

_RELEVANT_QUERY_RE = re.compile(
    r'考|期末|final|exam|quiz|test|复习|备考|冲刺|真题|讲义|课件|资料|课程|科目|哪门|哪些课|哪几门'
    r'|进度|排期|安排|计划|日程|时间表|timetable|schedule|几号|哪天|什么时候|何时|今天|明天|后天|这周|本周|下周|近期|最近|接下来|还剩|倒计时'
    r'|作业|未交|待交|缺交|提交|截止|ddl|deadline|due|任务|待办|todo|project|report|报告|论文|assignment|coursework|canvas'
    r'|状态|考完|结束|完成|历史|之前|以前|过去|过往|往期|已考|考过|回顾|[a-z]{2,4}\s*-?\s*\d{4}',
    re.IGNORECASE,
)
_HISTORY_QUERY_RE = re.compile(
    r'历史|过往|往期|过去|以前|之前|先前|早先|已考|考过|考完|已经考|考了(?:吗|没|哪些)?'
    r'|已过期|过期|回顾|复盘|\b(?:history|past|previous|completed|already\s+taken)\b',
    re.IGNORECASE,
)

_VERIFIED_DICT_KEYS = (
    'verified_at', 'confirmed_at', 'checked_at', 'updated_at', 'recorded_at', 'as_of',
    'verified_date', 'confirmed_date', 'checked_date', 'updated_date',
)
_EXAM_DATE_DICT_KEYS = ('exam_date', 'final_date', 'scheduled_date', 'date', 'slot', 'datetime', 'start_at', 'time')
_DUE_DICT_KEYS = ('due_at', 'due_date', 'due', 'deadline', 'ddl')
_TEXT_DICT_KEYS = ('type', 'kind', 'exam', 'assessment', 'event', 'title', 'name', 'status', 'slot', 'note', 'summary', 'detail', 'source')

_UPCOMING_LABELS = {
    'final_confirmed': '期末已确认',
    'final_scheduled': '期末排期',
    'exam_confirmed': '考试已确认',
}
_TODAY_LABELS = {
    'final_confirmed': '今日期末已确认',
    'final_scheduled': '今日期末排期',
    'exam_confirmed': '今日考试已确认',
}
_EXPIRED_UNCONFIRMED_LABELS = {
    'final_confirmed': '期末日期已过(未确认已考)',
    'final_scheduled': '期末日期已过(未确认已考)',
    'exam_confirmed': '考试日期已过(未确认已考)',
}
_DONE_LABELS = {
    'final_done': '期末已完成',
    'exam_done': '已记录考试完成',
}

__all__ = [
    'HKT',
    'INDEX_SCHEMA_VERSION',
    'CourseFact',
    'course_note',
    'load_course_facts',
    'sync_course_index',
]


@dataclass(frozen=True)
class CourseFact:
    code: str
    folder: str
    status: str
    exam_date: str | None
    verified_at: str | None
    pending_count: int
    next_due: str | None
    state_status: str


@dataclass(frozen=True)
class _ExamEvidence:
    kind: str
    exam_date: str | None
    verified_at: str
    rank: int
    order: int


def _today_hkt(now: datetime | date | None = None) -> str:
    if now is None:
        return datetime.now(HKT).date().isoformat()
    if isinstance(now, datetime):
        dt = now.astimezone(HKT) if now.tzinfo is not None else now.replace(tzinfo=HKT)
        return dt.date().isoformat()
    if isinstance(now, date):
        return now.isoformat()
    raise TypeError('now must be a date, datetime, or None')


def _normalize_ymd(year: int, month: int, day: int) -> str | None:
    if not 2020 <= year <= 2035:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _key_date(key: str) -> str | None:
    found: str | None = None
    for match in _KEY_DATE_RE.finditer(key):
        ymd = _normalize_ymd(int(match[1]), int(match[2]), int(match[3]))
        if ymd:
            found = ymd
    return found


def _find_dates(text: str) -> list[tuple[str, int, int]]:
    candidates: list[tuple[int, int, str]] = []
    for m in _ISO_DATETIME_TZ_RE.finditer(text):
        raw_iso = m[1].upper().replace(' ', 'T').replace('Z', '+00:00')
        try:
            dt = datetime.fromisoformat(raw_iso).astimezone(HKT)
        except ValueError:
            dt = None
        if dt is not None and 2020 <= dt.year <= 2035:
            candidates.append((m.start(), m.end(), dt.date().isoformat()))
    for regex in (_ISO_DATE_RE, _ZH_DATE_RE, _COMPACT_DATE_RE):
        for m in regex.finditer(text):
            ymd = _normalize_ymd(int(m[1]), int(m[2]), int(m[3]))
            if ymd:
                candidates.append((m.start(), m.end(), ymd))
    for m in _DMY_DATE_RE.finditer(text):
        ymd = _normalize_ymd(int(m[3]), _MONTHS[m[2].lower()[:4].rstrip('.')], int(m[1]))
        if ymd:
            candidates.append((m.start(), m.end(), ymd))
    for m in _MDY_DATE_RE.finditer(text):
        ymd = _normalize_ymd(int(m[3]), _MONTHS[m[1].lower()[:4].rstrip('.')], int(m[2]))
        if ymd:
            candidates.append((m.start(), m.end(), ymd))
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    merged: list[tuple[str, int, int]] = []
    last_end = -1
    for start, end, ymd in candidates:
        if start >= last_end:
            merged.append((ymd, start, end))
            last_end = end
    return merged


def _first_date(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    dates = _find_dates(value)
    return dates[0][0] if dates else None


def _inside_parens(text: str, pos: int) -> bool:
    depth = 0
    for ch in text[:pos]:
        if ch in '（(':
            depth += 1
        elif ch in '）)' and depth > 0:
            depth -= 1
    return depth > 0


def _is_verify_span(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 36):start]
    after = text[end:min(len(text), end + 16)]
    bracketed = start > 0 and end < len(text) and text[start - 1] == '[' and text[end] == ']' and start <= 2
    return bool(bracketed or _VERIFY_CUE_BEFORE_RE.search(before) or _VERIFY_CUE_AFTER_RE.search(after))


def _extract_dates_from_text(
    text: str, key_verified: str | None, *, is_done_record: bool,
) -> tuple[str | None, str | None]:
    dates = _find_dates(text)
    if not dates:
        exam_fallback = key_verified if is_done_record else None
        return exam_fallback, key_verified
    if len(dates) == 1:
        ymd, start, end = dates[0]
        if not is_done_record and _TBD_RE.search(text) and _is_verify_span(text, start, end):
            return None, max(filter(None, (key_verified, ymd)))
        return ymd, key_verified
    scored: list[tuple[int, int, str]] = []
    verify_dates: list[str] = [key_verified] if key_verified else []
    for idx, (ymd, start, end) in enumerate(dates):
        score = 0
        before = text[max(0, start - 36):start]
        after = text[end:min(len(text), end + 32)]
        if _RESCHEDULE_BEFORE_RE.search(before):
            score += 5
        if _CLOCK_NEAR_RE.search(after):
            score += 3
        elif _WEEKDAY_NEAR_RE.search(after):
            score += 2
        if _EXAM_CUE_BEFORE_RE.search(before):
            score += 2
        if not _inside_parens(text, start):
            score += 1
        if _is_verify_span(text, start, end):
            score -= 4
            verify_dates.append(ymd)
        scored.append((score, -idx, ymd))
    best_ymd = max(scored)[2]
    verified = max(verify_dates) if verify_dates else None
    return best_ymd, verified


def _strip_coursework_final(text: str) -> str:
    return _COURSEWORK_FINAL_RE.sub(' coursework_item ', text)


def _scope_flags(key: str, text: str) -> tuple[bool, bool]:
    cleaned_key = _strip_coursework_final(key)
    cleaned_text = _strip_coursework_final(text)
    key_final = bool(_EXPLICIT_FINAL_RE.search(cleaned_key))
    key_non_final = bool(_NON_FINAL_RE.search(cleaned_key))
    text_final = bool(_EXPLICIT_FINAL_RE.search(cleaned_text))
    text_non_final = bool(_NON_FINAL_RE.search(cleaned_text))
    if key_non_final and not key_final:
        return False, True
    if text_non_final and text_final:
        # In one unsplit sentence mentioning both End-Term/Quiz and Final, never assume Final
        # unless the key itself is `final_*` or Final Exam is explicitly the completed subject.
        if not key_final and not _EXAM_SUBJECT_DONE_RE.search(cleaned_text):
            return False, True
    is_non_final = key_non_final or text_non_final
    is_explicit_final = key_final or text_final
    return is_explicit_final, is_non_final and not is_explicit_final


def _split_clauses(text: str) -> list[str]:
    parts = [chunk.strip() for chunk in re.split(r'[;\n；。|]+', text) if chunk.strip()]
    refined: list[str] = []
    for part in parts:
        subparts = [s.strip() for s in re.split(r'[,，]', part) if s.strip()]
        if len(subparts) > 1 and any(_NON_FINAL_RE.search(s) for s in subparts) and any(
            _EXPLICIT_FINAL_RE.search(_strip_coursework_final(s)) for s in subparts
        ):
            refined.extend(subparts)
        else:
            refined.append(part)
    return refined or ([text.strip()] if text.strip() else [])


def _iter_exam_entries(data: dict[str, Any]) -> list[tuple[str, Any]]:
    entries: list[tuple[str, Any]] = []
    for key, value in data.items():
        if not isinstance(key, str) or _STUDY_MATERIAL_KEY_RE.search(key):
            continue
        if not _EXAM_KEY_RE.search(key):
            continue
        if isinstance(value, dict) and key.lower() in {'exam', 'exams', 'assessments', 'assessment', 'schedule'}:
            for sub_k, sub_v in value.items():
                if isinstance(sub_k, str) and not _STUDY_MATERIAL_KEY_RE.search(sub_k):
                    entries.append((f'{key}.{sub_k}', sub_v))
        elif isinstance(value, list) and key.lower() in {'exams', 'assessments'}:
            for idx, item in enumerate(islice(value, 20)):
                entries.append((f'{key}.{idx}', item))
        else:
            entries.append((key, value))
    return entries


def _dict_summary_text(value: dict[str, Any]) -> str:
    pieces: list[str] = []
    for k in _TEXT_DICT_KEYS:
        v = value.get(k)
        if isinstance(v, str) and v.strip():
            pieces.append(v.strip())
    return ' '.join(pieces)


def _dict_done_flag(key: str, value: dict[str, Any], summary: str) -> bool | None:
    for field in ('final_done', 'exam_done', 'done', 'completed', 'finished', 'taken'):
        flag = value.get(field)
        if isinstance(flag, bool):
            return flag
    status_raw = ' '.join(
        str(value.get(k, '')) for k in ('status', 'state', 'exam_status') if isinstance(value.get(k), str)
    ).strip()
    if status_raw:
        if _DONE_NEG_RE.search(status_raw):
            return False
        if _DONE_POS_RE.search(status_raw):
            return True
        if not _DONE_KEY_RE.search(key):
            return False
    if _DONE_NEG_RE.search(summary):
        return False
    if _DONE_KEY_RE.search(key):
        return True
    if _EXAM_SUBJECT_DONE_RE.search(summary):
        return True
    return None


def _dict_confirmed_flag(key: str, value: dict[str, Any], summary: str) -> bool | None:
    if isinstance(value.get('confirmed'), bool):
        return value['confirmed']
    if isinstance(value.get('verified'), bool):
        return value['verified']
    status_raw = ' '.join(str(value.get(k, '')) for k in ('status', 'state') if isinstance(value.get(k), str))
    if _UNCONFIRMED_RE.search(status_raw or summary):
        return False
    if re.search(r'confirmed|verified', key, re.IGNORECASE):
        return True
    if _CONFIRMED_RE.search(summary):
        return True
    if isinstance(value.get('source'), str) and value['source'].strip():
        return True
    return None


def _collect_dict_dates(
    key: str, value: dict[str, Any], summary: str, *, is_done: bool,
) -> tuple[str | None, str | None]:
    key_ver = _key_date(key)
    ver_candidates = [key_ver] if key_ver else []
    for vk in _VERIFIED_DICT_KEYS:
        d = _first_date(value.get(vk))
        if d:
            ver_candidates.append(d)
    exam_d: str | None = None
    for ek in _EXAM_DATE_DICT_KEYS:
        raw_val = value.get(ek)
        if isinstance(raw_val, str) and raw_val.strip():
            extracted, field_ver = _extract_dates_from_text(raw_val, key_ver, is_done_record=is_done)
            if field_ver:
                ver_candidates.append(field_ver)
            if extracted:
                exam_d = extracted
                break
    if exam_d is None and summary:
        exam_d, text_ver = _extract_dates_from_text(summary, key_ver, is_done_record=is_done)
        if text_ver:
            ver_candidates.append(text_ver)
    if exam_d is None and is_done and key_ver:
        exam_d = key_ver
    verified = max(ver_candidates) if ver_candidates else None
    return exam_d, verified


def _clause_is_done(key: str, clause: str, *, allow_key_done: bool) -> bool:
    if _DONE_NEG_RE.search(clause) or _TBD_RE.search(clause):
        return False
    if _EXAM_SUBJECT_DONE_RE.search(clause):
        return True
    if key in ('exam_next', 'exam_status') and re.search(
        r'(?:^|[–—])\s*COMPLETED(?=\s*[–—.]|$)', clause, re.IGNORECASE,
    ):
        return True
    if allow_key_done and _DONE_KEY_RE.search(key):
        return True
    if _SCHEDULE_ONLY_KEY_RE.search(key):
        return False
    return bool(re.fullmatch(r'\s*(?:completed|finished|done|taken|已完成|已考完|已考)\s*', clause, re.IGNORECASE))


def _evidence_from_clause(
    key: str,
    clause: str,
    order: int,
    non_final_dates: set[str],
    explicit_final_dates: set[str],
    *,
    allow_key_done: bool = True,
) -> _ExamEvidence | None:
    key_ver = _key_date(key)
    if _NO_FINAL_RE.search(clause):
        _, ver = _extract_dates_from_text(clause, key_ver, is_done_record=False)
        return _ExamEvidence('no_final', None, ver or '', 3, order)
    is_final, is_non_final = _scope_flags(key, clause)
    if is_non_final:
        return None
    if _CANCELLED_RE.search(clause):
        ex_d, ver = _extract_dates_from_text(clause, key_ver, is_done_record=False)
        return _ExamEvidence('cancelled', ex_d, ver or '', 3, order)
    is_done = _clause_is_done(key, clause, allow_key_done=allow_key_done)
    ex_d, ver = _extract_dates_from_text(clause, key_ver, is_done_record=is_done)
    if ex_d and ex_d in non_final_dates and not is_final:
        return None
    if ex_d and ex_d in explicit_final_dates:
        is_final = True
    if is_done:
        if ex_d is None and not _FINAL_DONE_KEY_RE.search(key) and not _EXAM_SUBJECT_DONE_RE.search(clause):
            return None
        effective_ver = ver or ex_d or ''
        if is_final:
            return _ExamEvidence('final_done', ex_d, effective_ver, 4, order)
        return _ExamEvidence('exam_done', ex_d, effective_ver, 3, order) if ex_d else None
    if not ex_d:
        return None
    unconfirmed = bool(_UNCONFIRMED_RE.search(clause))
    is_confirmed = not unconfirmed and bool(re.search(r'confirmed|verified|slot', key, re.IGNORECASE) or _CONFIRMED_RE.search(clause))
    if is_final:
        kind = 'final_confirmed' if is_confirmed else 'final_scheduled'
        return _ExamEvidence(kind, ex_d, ver or '', 3 if is_confirmed else 2, order)
    return _ExamEvidence('exam_confirmed', ex_d, ver or '', 2, order) if is_confirmed else None


def _dict_primary_non_final(value: dict[str, Any]) -> bool:
    head = ' '.join(
        str(value.get(k, ''))
        for k in ('type', 'kind', 'exam', 'assessment', 'event', 'title', 'name')
        if isinstance(value.get(k), str)
    )
    cleaned = _strip_coursework_final(head)
    return bool(_NON_FINAL_RE.search(cleaned) and not _EXPLICIT_FINAL_RE.search(cleaned))


def _evidence_from_dict(
    key: str, value: dict[str, Any], order: int, non_final_dates: set[str], explicit_final_dates: set[str],
) -> _ExamEvidence | None:
    if _dict_primary_non_final(value):
        return None
    summary = _dict_summary_text(value)
    if _NO_FINAL_RE.search(f'{key} {summary}'):
        _, ver = _collect_dict_dates(key, value, summary, is_done=False)
        return _ExamEvidence('no_final', None, ver or '', 3, order)
    is_final, is_non_final = _scope_flags(key, summary)
    if is_non_final:
        return None
    if _CANCELLED_RE.search(summary):
        ex_d, ver = _collect_dict_dates(key, value, summary, is_done=False)
        return _ExamEvidence('cancelled', ex_d, ver or '', 3, order)
    is_done = _dict_done_flag(key, value, summary) is True
    ex_d, ver = _collect_dict_dates(key, value, summary, is_done=is_done)
    if ex_d and ex_d in non_final_dates and not is_final:
        return None
    if ex_d and ex_d in explicit_final_dates:
        is_final = True
    if is_done:
        effective_ver = ver or ex_d or ''
        if is_final:
            return _ExamEvidence('final_done', ex_d, effective_ver, 4, order)
        return _ExamEvidence('exam_done', ex_d, effective_ver, 3, order) if ex_d else None
    confirmed_flag = _dict_confirmed_flag(key, value, summary)
    if not ex_d or (confirmed_flag is False and not is_final):
        return None
    if is_final:
        is_conf = confirmed_flag is True or (confirmed_flag is not False and bool(re.search(r'slot', key, re.IGNORECASE)))
        return _ExamEvidence(
            'final_confirmed' if is_conf else 'final_scheduled',
            ex_d, ver or '', 3 if is_conf else 2, order,
        )
    return _ExamEvidence('exam_confirmed', ex_d, ver or '', 2, order) if confirmed_flag is True else None


def _collect_scope_dates(raw_entries: list[tuple[str, Any]]) -> tuple[set[str], set[str]]:
    non_final_dates: set[str] = set()
    explicit_final_dates: set[str] = set()
    for key, value in raw_entries:
        key_ver = _key_date(key)
        if isinstance(value, str):
            for clause in _split_clauses(value):
                is_final, is_non_final = _scope_flags(key, clause)
                ex_d, _ = _extract_dates_from_text(clause, key_ver, is_done_record=False)
                if ex_d and is_non_final:
                    non_final_dates.add(ex_d)
                elif ex_d and is_final and not _TBD_RE.search(clause):
                    explicit_final_dates.add(ex_d)
        elif isinstance(value, dict):
            summary = _dict_summary_text(value)
            is_final, is_non_final = _scope_flags(key, summary)
            ex_d, _ = _collect_dict_dates(key, value, summary, is_done=False)
            if ex_d and is_non_final:
                non_final_dates.add(ex_d)
            elif ex_d and is_final:
                explicit_final_dates.add(ex_d)
    return non_final_dates, explicit_final_dates


def _collect_evidences(
    raw_entries: list[tuple[str, Any]], non_final_dates: set[str], explicit_final_dates: set[str],
) -> list[_ExamEvidence]:
    evidences: list[_ExamEvidence] = []
    order = 0
    for key, value in raw_entries:
        if isinstance(value, bool):
            is_final, is_non_final = _scope_flags(key, '')
            if value and is_final and not is_non_final and _DONE_KEY_RE.search(key):
                order += 1
                evidences.append(_ExamEvidence('final_done', None, _key_date(key) or '', 4, order))
        elif isinstance(value, str):
            clauses = _split_clauses(value)
            saw_non_final_clause = False
            for clause in clauses:
                order += 1
                _, clause_non_final = _scope_flags(key, clause)
                if clause_non_final:
                    saw_non_final_clause = True
                    continue
                ev = _evidence_from_clause(
                    key, clause, order, non_final_dates, explicit_final_dates,
                    allow_key_done=not saw_non_final_clause,
                )
                if ev is not None:
                    evidences.append(ev)
        elif isinstance(value, dict):
            order += 1
            ev = _evidence_from_dict(key, value, order, non_final_dates, explicit_final_dates)
            if ev is not None:
                evidences.append(ev)
    return evidences


def _done_supersedes_schedule(done_ev: _ExamEvidence, sched_ev: _ExamEvidence) -> bool:
    if done_ev.exam_date is not None:
        if done_ev.exam_date != sched_ev.exam_date:
            return False
        return not sched_ev.verified_at or not done_ev.verified_at or done_ev.verified_at >= sched_ev.verified_at
    if not sched_ev.verified_at:
        return True
    return bool(done_ev.verified_at and done_ev.verified_at >= sched_ev.verified_at)


def _merge_completion_evidence(
    best: _ExamEvidence, evidences: list[_ExamEvidence], *, has_explicit_final: bool,
) -> tuple[str, str | None, str | None]:
    kind = 'final_confirmed' if (best.kind == 'exam_confirmed' and has_explicit_final) else best.kind
    exam_date = best.exam_date
    verified_at = best.verified_at or None
    if kind in _UPCOMING_LABELS:
        done_matches = [e for e in evidences if e.kind in _DONE_LABELS and _done_supersedes_schedule(e, best)]
        if done_matches:
            top_done = max(done_matches, key=lambda e: (e.verified_at, e.rank, e.order))
            kind = 'final_done' if (top_done.kind == 'final_done' or kind.startswith('final_')) else 'exam_done'
            if top_done.verified_at and (not verified_at or top_done.verified_at > verified_at):
                verified_at = top_done.verified_at
    elif kind == 'final_done' and exam_date is None:
        dated_finals = [e for e in evidences if e.exam_date and e.kind.startswith('final_')]
        if dated_finals:
            exam_date = max(dated_finals, key=lambda e: (e.verified_at, e.rank, e.order)).exam_date
    return kind, exam_date, verified_at


def _resolve_exam_fact(data: dict[str, Any]) -> tuple[str, str | None, str | None]:
    raw_entries = _iter_exam_entries(data)
    non_final_dates, explicit_final_dates = _collect_scope_dates(raw_entries)
    evidences = _collect_evidences(raw_entries, non_final_dates, explicit_final_dates)
    if not evidences:
        return 'unknown', None, None
    best = max(evidences, key=lambda e: (e.verified_at, e.rank, e.order))
    if best.kind == 'cancelled':
        return 'unknown', None, best.verified_at or None
    return _merge_completion_evidence(best, evidences, has_explicit_final=bool(explicit_final_dates))


def _item_due_date(item: Any) -> str | None:
    if isinstance(item, str):
        return _first_date(item)
    if isinstance(item, dict):
        for k in _DUE_DICT_KEYS:
            d = _first_date(item.get(k))
            if d:
                return d
    return None


def _dict_task_is_pending(item: dict[str, Any], *, mode: str) -> bool:
    if item.get('submitted') is True or item.get('completed') is True or item.get('done') is True:
        return False
    if item.get('submitted') is False:
        return True
    accepted = _COURSEWORK_PENDING_STATES if mode == 'explicit' else _EXPLICIT_UNSUBMITTED_STATES
    for key in ('workflow_state', 'status', 'state'):
        raw = item.get(key)
        if isinstance(raw, str) and raw.strip():
            norm = raw.strip().casefold()
            if norm in _TASK_DONE_STATES:
                return False
            if norm in accepted or _HAS_UNSUBMITTED_TEXT_RE.search(raw):
                return True
    if mode == 'generic':
        probe = ' '.join(str(item.get(k, '')) for k in ('title', 'name', 'task', 'note', 'detail') if isinstance(item.get(k), str))
        return bool(probe and not _NO_PENDING_TEXT_RE.search(probe) and _HAS_UNSUBMITTED_TEXT_RE.search(probe))
    return mode == 'explicit'


def _str_task_is_pending(text: str, *, mode: str) -> bool:
    stripped = text.strip()
    if not stripped or stripped.startswith(('[x]', '[X]', '✓', '✔')):
        return False
    norm = stripped.casefold()
    if norm in _TASK_DONE_STATES or _NO_PENDING_TEXT_RE.search(stripped):
        return False
    if norm in _EXPLICIT_UNSUBMITTED_STATES or _HAS_UNSUBMITTED_TEXT_RE.search(stripped):
        return True
    # Only an explicitly unsubmitted-named container treats bare assignment titles as unsubmitted;
    # generic `pending` / `todo` lists hold study checkpoints (e.g. 'W01-W07 (Wind)', 'M01-M06').
    return mode == 'explicit'


def _count_container_pending(value: Any, *, mode: str) -> tuple[int, list[str]]:
    dues: list[str] = []
    if isinstance(value, bool):
        return (1 if (value and mode == 'explicit') else 0), dues
    if isinstance(value, int):
        return (max(0, value) if mode == 'explicit' else 0), dues
    if isinstance(value, str):
        if _str_task_is_pending(value, mode=mode):
            due = _first_date(value)
            return 1, ([due] if due else [])
        return 0, dues
    if isinstance(value, list):
        count = 0
        for item in islice(value, 80):
            pending = (
                _dict_task_is_pending(item, mode=mode)
                if isinstance(item, dict)
                else _str_task_is_pending(item, mode=mode)
                if isinstance(item, str)
                else False
            )
            if pending:
                count += 1
                due = _item_due_date(item)
                if due:
                    dues.append(due)
        return count, dues
    if isinstance(value, dict):
        if any(k in value for k in ('status', 'state', 'workflow_state', 'submitted', 'due', 'due_at', 'title')):
            if _dict_task_is_pending(value, mode=mode):
                due = _item_due_date(value)
                return 1, ([due] if due else [])
            return 0, dues
        count = 0
        for sub_val in islice(value.values(), 80):
            sub_count, sub_dues = _count_container_pending(sub_val, mode=mode)
            count += sub_count
            dues.extend(sub_dues)
        return count, dues
    return 0, dues


def _resolve_pending_work(data: dict[str, Any]) -> tuple[int, str | None]:
    explicit_total = 0
    generic_total = 0
    container_total = 0
    status_hint = 0
    dues: list[str] = []

    for key, value in data.items():
        if not isinstance(key, str) or _STUDY_TOPIC_KEY_RE.search(key):
            continue
        norm = key.strip().casefold()
        if norm in {'unsubmitted_count', 'missing_submissions_count'} and isinstance(value, int) and not isinstance(value, bool):
            explicit_total += max(0, value)
        elif _EXPLICIT_PENDING_KEY_RE.match(norm):
            c, d = _count_container_pending(value, mode='explicit')
            explicit_total += c
            dues.extend(d)
        elif _GENERIC_TASK_KEY_RE.match(norm):
            c, d = _count_container_pending(value, mode='generic')
            generic_total += c
            dues.extend(d)
        elif _COURSEWORK_CONTAINER_KEY_RE.match(norm):
            c, d = _count_container_pending(value, mode='coursework')
            container_total += c
            dues.extend(d)
        elif _COURSEWORK_STATUS_KEY_RE.match(norm) and isinstance(value, str):
            if not _NO_PENDING_TEXT_RE.search(value) and _HAS_UNSUBMITTED_TEXT_RE.search(value):
                status_hint = max(status_hint, 1)
                due = _first_date(value)
                if due:
                    dues.append(due)

    primary = max(explicit_total, container_total) + generic_total
    total = primary if primary > 0 else status_hint
    next_due = min(dues) if dues else None
    return total, next_due


def _read_regular_bytes(path: Path, max_bytes: int) -> tuple[bytes | None, tuple[int, int] | None]:
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    try:
        if path.is_symlink():
            return None, None
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
            return None, None
        return None, None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None, (st.st_size, st.st_mtime_ns)
        chunks: list[bytes] = []
        remaining = max_bytes + 1
        while remaining > 0:
            block = os.read(fd, min(65536, remaining))
            if not block:
                break
            chunks.append(block)
            remaining -= len(block)
        raw = b''.join(chunks)
        if len(raw) > max_bytes:
            return None, (len(raw), st.st_mtime_ns)
        return raw, (st.st_size, st.st_mtime_ns)
    except OSError:
        return None, None
    finally:
        os.close(fd)


def _valid_study_home(home: Path) -> bool:
    if not isinstance(home, Path) or not home.is_absolute() or '..' in home.parts or home.name != 'study-assistant':
        return False
    if home.is_symlink() or not home.is_dir():
        return False
    if home.parent.name == 'profiles':
        if home.parent.is_symlink() or home.parent.parent.is_symlink():
            return False
    return True


def _resolve_study_home(root: Path) -> Path | None:
    if not isinstance(root, Path) or not root.is_absolute() or '..' in root.parts or root.is_symlink():
        raise ValueError('Expected an absolute non-symlink root path')
    if root.name == 'study-assistant':
        if root.parent.name == 'profiles' and (root.parent.is_symlink() or root.parent.parent.is_symlink()):
            raise ValueError('Unsafe profile parent link')
        return root if root.is_dir() else None
    profiles_dir = root / 'profiles'
    if profiles_dir.is_symlink():
        raise ValueError('Unsafe profiles directory link')
    study_home = profiles_dir / 'study-assistant'
    if study_home.is_symlink():
        raise ValueError('Unsafe study-assistant profile link')
    return study_home if study_home.is_dir() else None


def _iter_course_dirs(home: Path) -> list[Path]:
    exam_root = home / 'pass-all-exams'
    courses_dir = exam_root / 'courses'
    if exam_root.is_symlink() or courses_dir.is_symlink() or not courses_dir.is_dir():
        return []
    try:
        entries = list(islice(courses_dir.iterdir(), _MAX_COURSES))
    except OSError:
        return []
    return sorted(
        (p for p in entries if _COURSE_CODE_RE.fullmatch(p.name) and not p.is_symlink() and p.is_dir()),
        key=lambda p: p.name.casefold(),
    )


def _parse_course_dir(course_dir: Path) -> tuple[CourseFact, str]:
    code = course_dir.name.upper()
    state_path = course_dir / 'state.json'
    if state_path.is_symlink():
        return CourseFact(code, course_dir.name, 'unknown', None, None, 0, None, 'corrupt'), 'symlink'
    if not state_path.exists():
        return CourseFact(code, course_dir.name, 'unknown', None, None, 0, None, 'missing'), 'missing'
    raw, meta = _read_regular_bytes(state_path, _MAX_STATE_BYTES)
    if raw is None or meta is None:
        return CourseFact(code, course_dir.name, 'unknown', None, None, 0, None, 'corrupt'), 'unreadable'
    digest = hashlib.sha256(raw).hexdigest()[:16]
    stamp = f'{meta[0]}:{meta[1]}:{digest}'
    try:
        parsed = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError):
        return CourseFact(code, course_dir.name, 'unknown', None, None, 0, None, 'corrupt'), stamp
    if not isinstance(parsed, dict):
        return CourseFact(code, course_dir.name, 'unknown', None, None, 0, None, 'corrupt'), stamp
    status, exam_date, verified_at = _resolve_exam_fact(parsed)
    pending_count, next_due = _resolve_pending_work(parsed)
    return (
        CourseFact(code, course_dir.name, status, exam_date, verified_at, pending_count, next_due, 'ok'),
        stamp,
    )


def _scan_live_courses(home: Path) -> tuple[tuple[CourseFact, ...], dict[str, str]]:
    facts: list[CourseFact] = []
    sources: dict[str, str] = {}
    for course_dir in _iter_course_dirs(home):
        fact, stamp = _parse_course_dir(course_dir)
        facts.append(fact)
        sources[course_dir.name] = stamp
    return tuple(facts), sources


def _current_source_fast_stamps(home: Path) -> dict[str, str]:
    stamps: dict[str, str] = {}
    for course_dir in _iter_course_dirs(home):
        state_path = course_dir / 'state.json'
        if state_path.is_symlink():
            stamps[course_dir.name] = 'symlink'
            continue
        try:
            st = state_path.lstat()
        except FileNotFoundError:
            stamps[course_dir.name] = 'missing'
            continue
        except OSError:
            stamps[course_dir.name] = 'unreadable'
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_STATE_BYTES:
            stamps[course_dir.name] = 'unreadable'
        else:
            stamps[course_dir.name] = f'{st.st_size}:{st.st_mtime_ns}:'
    return stamps


def _stamps_match(recorded: Any, fast_live: dict[str, str]) -> bool:
    if not isinstance(recorded, dict) or set(recorded) != set(fast_live):
        return False
    for folder, fast in fast_live.items():
        rec = recorded.get(folder)
        if not isinstance(rec, str):
            return False
        if fast.endswith(':'):
            if not rec.startswith(fast):
                return False
        elif rec != fast:
            return False
    return True


def _bucket_for(fact: CourseFact, today_iso: str) -> str:
    if fact.exam_date and fact.exam_date >= today_iso and fact.status in _UPCOMING_LABELS:
        return 'upcoming_exam'
    if fact.pending_count > 0:
        return 'pending_work'
    if fact.status in _DONE_LABELS:
        return 'completed_exam'
    if fact.exam_date and fact.exam_date < today_iso and fact.status in _UPCOMING_LABELS:
        return 'expired_unconfirmed'
    if fact.status == 'no_final':
        return 'no_final'
    return 'unknown'


def _fact_from_dict(raw: Any) -> CourseFact | None:
    if not isinstance(raw, dict):
        return None
    code = raw.get('code')
    folder = raw.get('folder')
    status = raw.get('status')
    exam_date = raw.get('exam_date')
    verified_at = raw.get('verified_at')
    pending_count = raw.get('pending_count')
    next_due = raw.get('next_due')
    state_status = raw.get('state_status')
    valid_statuses = {'final_confirmed', 'final_scheduled', 'exam_confirmed', 'final_done', 'exam_done', 'no_final', 'unknown'}
    if (
        not isinstance(code, str) or not _COURSE_CODE_RE.fullmatch(code)
        or not isinstance(folder, str) or not _COURSE_CODE_RE.fullmatch(folder)
        or status not in valid_statuses
        or (exam_date is not None and (not isinstance(exam_date, str) or _first_date(exam_date) != exam_date))
        or (verified_at is not None and (not isinstance(verified_at, str) or _first_date(verified_at) != verified_at))
        or not isinstance(pending_count, int) or isinstance(pending_count, bool) or pending_count < 0
        or (next_due is not None and (not isinstance(next_due, str) or _first_date(next_due) != next_due))
        or state_status not in {'ok', 'missing', 'corrupt'}
    ):
        return None
    return CourseFact(code, folder, status, exam_date, verified_at, pending_count, next_due, state_status)


def _parse_index_payload(raw_bytes: bytes) -> dict[str, Any] | None:
    try:
        payload = json.loads(raw_bytes.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None
    if (
        not isinstance(payload, dict)
        or payload.get('schema_version') != INDEX_SCHEMA_VERSION
        or not isinstance(payload.get('as_of'), str)
        or not isinstance(payload.get('courses'), list)
        or not isinstance(payload.get('sources'), dict)
        or not isinstance(payload.get('buckets'), dict)
    ):
        return None
    parsed_courses = [_fact_from_dict(item) for item in payload['courses']]
    if any(item is None for item in parsed_courses):
        return None
    return {**payload, '_parsed_courses': tuple(item for item in parsed_courses if item is not None)}


def _read_valid_index(index_path: Path) -> dict[str, Any] | None:
    raw, _ = _read_regular_bytes(index_path, _MAX_STATE_BYTES)
    if raw is None:
        return None
    return _parse_index_payload(raw)


def load_course_facts(home: Path, *, now: datetime | date | None = None) -> tuple[CourseFact, ...]:
    """Load sanitized course facts for study-assistant, preferring a fresh private index."""
    _ = _today_hkt(now)  # Validates `now` shape eagerly.
    if not _valid_study_home(home):
        return ()
    data_dir = home / 'personal-data'
    index_path = data_dir / _INDEX_FILE
    if not data_dir.is_symlink() and not index_path.is_symlink() and index_path.is_file():
        loaded = _read_valid_index(index_path)
        if loaded is not None and _stamps_match(loaded['sources'], _current_source_fast_stamps(home)):
            return loaded['_parsed_courses']
    facts, _ = _scan_live_courses(home)
    return facts


def _build_index_document(
    facts: tuple[CourseFact, ...], sources: dict[str, str], today_iso: str,
) -> dict[str, Any]:
    buckets: dict[str, list[str]] = {
        'upcoming_exam': [],
        'pending_work': [],
        'expired_unconfirmed': [],
        'completed_exam': [],
        'no_final': [],
        'unknown': [],
    }
    serialized_courses: list[dict[str, Any]] = []
    for fact in facts:
        bucket = _bucket_for(fact, today_iso)
        buckets[bucket].append(fact.code)
        serialized_courses.append({**asdict(fact), 'bucket': bucket})
    # Normalize source stamps in semantic comparison by content digest, keeping stat hints for fast runtime checks.
    content_sig = {k: v.rsplit(':', 1)[-1] for k, v in sorted(sources.items())}
    return {
        'schema_version': INDEX_SCHEMA_VERSION,
        'timezone': 'UTC+08:00',
        'as_of': today_iso,
        'buckets': buckets,
        'courses': serialized_courses,
        'sources': dict(sorted(sources.items())),
        'content_digest': hashlib.sha256(
            json.dumps([today_iso, serialized_courses, content_sig], sort_keys=True).encode('utf-8')
        ).hexdigest(),
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError('Refusing to write through a symlink')
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix='.course-index-', suffix='.tmp')
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(encoded)
        if path.is_symlink():
            raise ValueError('Refusing to replace a symlink')
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            log.debug('Temporary index cleanup skipped')
        raise


def _check_storage_links(data_dir: Path, index_path: Path, prev_path: Path) -> None:
    if data_dir.is_symlink() or index_path.is_symlink() or prev_path.is_symlink():
        raise ValueError('Unsafe symlink in study-assistant personal-data')


def _rollback_index(study_home: Path, *, apply: bool) -> dict[str, Any]:
    data_dir = study_home / 'personal-data'
    index_path = data_dir / _INDEX_FILE
    prev_path = data_dir / _PREV_INDEX_FILE
    _check_storage_links(data_dir, index_path, prev_path)
    prev_doc = _read_valid_index(prev_path) if prev_path.exists() else None
    has_current = index_path.exists()
    if prev_doc is not None:
        clean_prev = {k: v for k, v in prev_doc.items() if not k.startswith('_')}
        if apply:
            _atomic_write_json(index_path, clean_prev)
            prev_path.unlink(missing_ok=True)
        return {
            'status': 'ok',
            'action': 'rollback_restored',
            'applied': apply,
            'changed': True,
            'index_path': str(index_path),
            'as_of': clean_prev.get('as_of'),
            'buckets': clean_prev.get('buckets', {}),
        }
    if has_current:
        if apply:
            index_path.unlink(missing_ok=True)
        return {
            'status': 'ok',
            'action': 'rollback_cleared',
            'applied': apply,
            'changed': True,
            'index_path': str(index_path),
            'buckets': {},
        }
    return {
        'status': 'ok',
        'action': 'rollback_noop',
        'applied': apply,
        'changed': False,
        'index_path': str(index_path),
        'buckets': {},
    }


def sync_course_index(
    root: Path,
    *,
    apply: bool = False,
    rollback: bool = False,
    now: datetime | date | None = None,
) -> dict[str, Any]:
    """Build or roll back the safe course status index under study-assistant/personal-data."""
    today_iso = _today_hkt(now)
    study_home = _resolve_study_home(root)
    if study_home is None:
        return {
            'status': 'no_profile',
            'applied': False,
            'changed': False,
            'as_of': today_iso,
            'course_count': 0,
            'buckets': {},
        }
    if rollback:
        return _rollback_index(study_home, apply=apply)

    data_dir = study_home / 'personal-data'
    index_path = data_dir / _INDEX_FILE
    prev_path = data_dir / _PREV_INDEX_FILE
    _check_storage_links(data_dir, index_path, prev_path)

    facts, sources = _scan_live_courses(study_home)
    desired = _build_index_document(facts, sources, today_iso)
    existing = _read_valid_index(index_path) if index_path.exists() else None
    changed = existing is None or existing.get('content_digest') != desired['content_digest']

    if changed and apply:
        data_dir.mkdir(mode=0o700, exist_ok=True)
        _check_storage_links(data_dir, index_path, prev_path)
        if existing is not None:
            clean_existing = {k: v for k, v in existing.items() if not k.startswith('_')}
            _atomic_write_json(prev_path, clean_existing)
        _atomic_write_json(index_path, desired)

    rollback_ready = prev_path.is_file() or (changed and apply and existing is not None)
    return {
        'status': 'ok',
        'applied': bool(apply and changed),
        'changed': changed,
        'as_of': today_iso,
        'course_count': len(facts),
        'buckets': desired['buckets'],
        'index_path': str(index_path),
        'rollback_available': rollback_ready,
    }


def _course_mentioned(fact: CourseFact, lowered_text: str) -> bool:
    for token in {fact.code.casefold(), fact.folder.casefold()}:
        if token in lowered_text:
            return True
        m = re.fullmatch(r'([a-z]{2,4})[-_]?(\d{4}[a-z]?)', token)
        if m and re.search(rf'\b{re.escape(m[1])}\s*[-_]?\s*{re.escape(m[2])}\b', lowered_text):
            return True
    return False


def _pending_suffix(fact: CourseFact) -> str:
    if fact.pending_count <= 0:
        return ''
    if fact.next_due:
        return f'未交{fact.pending_count}项(截止{fact.next_due})'
    return f'未交{fact.pending_count}项'


def _format_active_item(fact: CourseFact, today_iso: str, *, mentioned: bool) -> tuple[str, bool]:
    """Format one course for the default view (expired exams excluded; pending work kept)."""
    pending = _pending_suffix(fact)
    is_expired_or_done = (
        fact.status in _DONE_LABELS
        or (fact.exam_date is not None and fact.exam_date < today_iso and fact.status in _UPCOMING_LABELS)
    )
    if fact.exam_date and fact.exam_date >= today_iso and fact.status in _UPCOMING_LABELS:
        label = (_TODAY_LABELS if fact.exam_date == today_iso else _UPCOMING_LABELS)[fact.status]
        extra = f'+{pending}' if pending else ''
        return f'{fact.code} {fact.exam_date} {label}{extra}', False
    if is_expired_or_done:
        if pending:
            return f'{fact.code} {pending}', True
        return '', True
    if fact.status == 'no_final':
        if pending:
            return f'{fact.code} 无期末考+{pending}', False
        return (f'{fact.code} 无期末考', False) if mentioned else ('', False)
    if pending:
        return f'{fact.code} {pending}', False
    if mentioned:
        return f'{fact.code} 暂无已核对期末记录', False
    return '', False


def _format_history_item(fact: CourseFact, today_iso: str, *, mentioned: bool) -> str:
    """Format one course when the user explicitly requests historical/completed exam facts."""
    pending = _pending_suffix(fact)
    extra = f'+{pending}' if pending else ''
    if fact.status in _DONE_LABELS:
        date_part = f' {fact.exam_date}' if fact.exam_date else ''
        return f'{fact.code}{date_part} {_DONE_LABELS[fact.status]}{extra}'
    if fact.exam_date and fact.status in _UPCOMING_LABELS:
        if fact.exam_date < today_iso:
            return f'{fact.code} {fact.exam_date} {_EXPIRED_UNCONFIRMED_LABELS[fact.status]}{extra}'
        label = (_TODAY_LABELS if fact.exam_date == today_iso else _UPCOMING_LABELS)[fact.status]
        return f'{fact.code} {fact.exam_date} {label}{extra}'
    if fact.status == 'no_final':
        return f'{fact.code} 无期末考{extra}'
    if pending:
        return f'{fact.code} {pending}'
    if mentioned:
        return f'{fact.code} 暂无已核对期末记录'
    return ''


def course_note(
    home: Path,
    text: str,
    turn_id: str,
    *,
    now: datetime | date | None = None,
) -> str:
    """Return a concise UTC+8 timeliness note for study-assistant turns, or '' when unneeded."""
    if not isinstance(text, str) or not isinstance(turn_id, str) or not _valid_study_home(home):
        return ''
    facts = load_course_facts(home, now=now)
    if not facts:
        return ''
    lowered = text.casefold()
    mentioned_codes = {fact.code for fact in facts if _course_mentioned(fact, lowered)}
    if not mentioned_codes and not _RELEVANT_QUERY_RE.search(text):
        return ''

    today_iso = _today_hkt(now)
    wants_history = bool(_HISTORY_QUERY_RE.search(text))
    ordered = sorted(
        facts,
        key=lambda f: (
            f.code not in mentioned_codes,
            f.exam_date is None,
            f.exam_date or '9999-99-99',
            f.code,
        ),
    )

    items: list[str] = []
    excluded_past = False
    if wants_history:
        for fact in ordered:
            line = _format_history_item(fact, today_iso, mentioned=fact.code in mentioned_codes)
            if line:
                items.append(line)
    else:
        for fact in ordered:
            line, was_past = _format_active_item(fact, today_iso, mentioned=fact.code in mentioned_codes)
            excluded_past = excluded_past or was_past
            if line:
                items.append(line)
        if not items and any(f.status == 'no_final' for f in ordered):
            items.extend(f'{f.code} 无期末考' for f in ordered if f.status == 'no_final')

    header = f'当前东八区日期：{today_iso}（以此覆盖系统提示中的旧日期）。'
    if items:
        label = '课程时效（含历史）' if wants_history else '课程时效'
        body = f'{label}：' + '；'.join(items[:24]) + '。'
    elif excluded_past:
        body = '当前无未到期明确期末考。'
    else:
        body = '当前无已核对期末考或未交事项记录。'

    tail_parts: list[str] = []
    if excluded_past and not wants_history:
        tail_parts.append('已默认排除过期考试（需核对过往请明确查历史）')
    tail_parts.append('过期考试不等于已考过、已考不等于课程任务全清，未知勿编造。')
    return header + body + '；'.join(tail_parts)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pos_root', nargs='?', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--root', dest='opt_root', type=Path, help='Hermes root or study-assistant profile path')
    parser.add_argument('--apply', action='store_true', help='Atomically write or roll back the course index')
    parser.add_argument('--rollback', action='store_true', help='Restore previous index snapshot (or clear if none)')
    args = parser.parse_args(argv)
    if args.opt_root and args.pos_root and args.opt_root != args.pos_root:
        parser.error('Conflicting positional root and --root')
    root = args.opt_root or args.pos_root
    if root is None:
        parser.error('the following arguments are required: --root')
    result = sync_course_index(root, apply=args.apply, rollback=args.rollback)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
