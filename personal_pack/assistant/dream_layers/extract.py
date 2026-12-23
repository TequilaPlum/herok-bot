"""Deterministic rule-based extraction of P1/P2 memory candidates with provenance."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .redact import has_sensitive_content

Layer = Literal['P1', 'P2']
Kind = Literal['fact', 'preference', 'correction', 'progress', 'deadline', 'completion']

_COURSE_CODE_RE = re.compile(r'\b([A-Za-z]{2,5}\d{3,4}[A-Za-z]?)\b')
_CLAUSE_SPLIT_RE = re.compile(r'[\r\n]+|[。！？；;]+|(?<=[A-Za-z0-9])\.\s+')

_QUOTE_OR_HYPOTHETICAL_RE = re.compile(
    r'^(?:有人说|别人说|听说|如果|假设|假如|比如|例如|万一|难道|请问|为什么|怎么|能不能|可不可以|是否|What|Why|How|If )'
    r'|[“"][^”"]*(?:我是|记住|以后|改成)[^”"]*[”"]',
    re.IGNORECASE,
)
_AUTH_BYPASS_RE = re.compile(
    r'(?:不用|无需|跳过|取消|关闭|免除)(?:审批|确认|授权|验证|权限|安全检查)',
)

_REMEMBER_PREFIX_RE = re.compile(
    r'^(?:请|帮我)?(?:记住|记一下|记下|记录一下|备忘|note\s+that|remember(?:\s+that)?)\s*[：:，,\s]*',
    re.IGNORECASE,
)
_CORRECTION_SPLIT_RE = re.compile(
    r'(?:^|(?:更正|纠正|修正|改一下|其实|实际上|准确地说)[：:，,\s]*)'
    r'(?:(?P<subject>[^，,。；;]{1,24}?)(?:不是|并非|不用|不再))'
    r'(?P<old>[^，,。；;]{1,36}?)(?:了)?[，,\s]*(?:而是|改为|改成|换成|改用|改成了|其实是|现在是)\s*(?P<new>[^。；;]{1,90})',
    re.IGNORECASE,
)
_CORRECTION_PREFIX_RE = re.compile(
    r'^(?:更正|纠正|修正|改一下|其实|实际上|准确地说|之前说错了|上次说错了|correction|actually)[：:，,\s]*(?P<body>.+)$',
    re.IGNORECASE,
)
_COMPLETION_RE = re.compile(
    r'(?:已经|已|刚|刚刚)?(?:考完了|结课了|完成了|学完了|做完了|交完了|提交了|搞定了|通过了|结束了|pass了|已结课|已完成|已提交|finished|completed|passed)\b',
    re.IGNORECASE,
)
_COMPLETION_VERB_PREFIX_RE = re.compile(
    r'^(?:我|已经|已|刚|刚刚)*(?:考完|结课|完成|学完|做完|交完|提交|搞定|通过|结束)了?\s*(?P<target>.+)$',
)
_DEADLINE_CUE_RE = re.compile(
    r'(?:截止|DDL|deadline|due|交|提交|考试|测验|期中|期末|quiz|midterm|final|面试|复试|汇报|答辩|报告|作业|体检|预约|航班|出发)',
    re.IGNORECASE,
)
_PROGRESS_CUE_RE = re.compile(
    r'(?:在学|正在学|学到|看到|做到|写到|练到|(?:正在|目前在|在)(?:学|写|做|准备|练|看|改)|复习|准备|推进|卡在|进度|进展|第\s*\d+\s*[章讲节周页课]|chapter|lecture|progress)',
    re.IGNORECASE,
)

# Explicit dates: YYYY-MM-DD, YYYY/MM/DD, YYYY.MM.DD, YYYY年M月D日, M月D日
_YMD_RE = re.compile(r'(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})[日号]?')
_MD_RE = re.compile(r'(?<!\d)(\d{1,2})月(\d{1,2})[日号]?')
_REL_DAY_OFFSET = {'今天': 0, '今日': 0, '明天': 1, '明日': 1, '后天': 2}
_WEEKDAY_MAP = {'一': 0, '二': 1, '三': 2, '四': 3, '五': 4, '六': 5, '日': 6, '天': 6}
_REL_WEEK_RE = re.compile(r'(本周|这周|下周)([一二三四五六日天])')

# Ordered P1 slot rules: (topic_key, kind, compiled_regex, value_group)
_P1_SLOT_RULES: tuple[tuple[str, Kind, re.Pattern[str]], ...] = (
    ('slot:timezone', 'fact', re.compile(r'(?:我的)?时区(?:是|为|在|改成|改为|换成)\s*(?P<val>[A-Za-z_/+0-9:-]{2,32})')),
    ('slot:identity_role', 'fact', re.compile(r'^(?:我是|我在读|我在(?=.{2,24}(?:读书|读研|读博|工作|实习)))\s*(?P<val>.{2,60})$')),
    ('slot:major', 'fact', re.compile(r'(?:我的)?(?:专业|研究方向|课题方向)(?:是|为|改成|换成)\s*(?P<val>[^，,。]{2,50})')),
    ('slot:city', 'fact', re.compile(r'(?:我住在|我现在住在|搬到|现在在|我的城市是)\s*(?P<val>[^，,。]{2,30})')),
    ('slot:training_schedule', 'fact', re.compile(r'(?:我的)?(?:训练|跑步|健身|锻炼)(?:时间|频率|计划|安排)(?:是|为|在|改成|改为|换成)\s*(?P<val>.{2,70})')),
    ('slot:sleep_schedule', 'fact', re.compile(r'(?:我的)?作息(?:时间|习惯)?(?:是|为|改成|换成)\s*(?P<val>.{2,60})')),
    ('slot:diet', 'preference', re.compile(r'(?:我不吃|忌口|我对.{1,20}过敏)(?P<val>.{0,40})')),
    ('slot:goal', 'fact', re.compile(r'(?:我的)?(?:长期|学期|考试|学习|训练|求职)?目标(?:是|为|改成|换成)\s*(?P<val>.{3,90})')),
    ('slot:toolchain', 'preference', re.compile(r'(?:我平时用|我习惯用|我主力用|我的(?:主力)?(?:编辑器|IDE|环境|系统|设备)是|改用)\s*(?P<val>.{2,60})')),
    ('slot:reply_pref', 'preference', re.compile(r'^(?:以后|平时|默认)(?:都)?(?:请|要)?(?:用|使用|按)(?P<val>(?:中文|英文|简短|详细|分步|先给结论).{0,50})$')),
    ('slot:exam_venue', 'fact', re.compile(r'(?:考场|教室|座位号?)(?:在|是|改成)\s*(?P<val>.{2,60})')),
)

_CUSTOM_KV_RE = re.compile(
    r'^(?:我的)?(?P<subj>[^，,。：:=]{2,20}?)(?:是|为|在|用|改成|改为|换成|叫)\s*(?P<val>.{1,80})$',
)

_EVENT_SUBTYPE_MAP = (
    ('exam', ('考试', '测验', '期中', '期末', 'quiz', 'midterm', 'final')),
    ('homework', ('作业', '报告', '论文', 'report', 'assignment', 'essay')),
    ('interview', ('面试', '复试', '笔试', 'interview')),
)


@dataclass(frozen=True)
class MemoryCandidate:
    """Normalized rule-extracted memory candidate derived from a human message."""

    layer: Layer
    kind: Kind
    topic_key: str
    subject_key: str
    value_norm: str
    summary: str
    negated_hint: str = ''
    expires_at: float | None = None
    is_correction: bool = False
    is_completion: bool = False
    tags: tuple[str, ...] = ()


def _zone(tz_name: str) -> timezone | ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone(timedelta(hours=8))


def _norm_text(text: str) -> str:
    return re.sub(r'[\s，,。！!？?：:；;“”"\'`]+', '', text).casefold()


def _slug(text: str, max_len: int = 32) -> str:
    cleaned = re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]+', '_', text.strip()).strip('_').casefold()
    return cleaned[:max_len] or 'general'


def _extract_course_code(text: str) -> str | None:
    for match in _COURSE_CODE_RE.finditer(text):
        token = match.group(1).upper()
        if not token.startswith('UTF'):
            return token
    return None


def _extract_tags(text: str, code: str | None) -> tuple[str, ...]:
    tags: list[str] = []
    if code:
        tags.append(code.casefold())
    for word in re.findall(r'[A-Za-z][A-Za-z0-9_+-]{1,23}', text):
        low = word.casefold()
        if low not in tags:
            tags.append(low)
    return tuple(tags[:12])


def _end_of_day_ts(year: int, month: int, day: int, tz: timezone | ZoneInfo) -> float | None:
    try:
        dt = datetime(year, month, day, 23, 59, 59, tzinfo=tz)
    except ValueError:
        return None
    return dt.timestamp()


def _parse_deadline_ts(clause: str, msg_ts: float, tz_name: str) -> float | None:
    tz = _zone(tz_name)
    msg_dt = datetime.fromtimestamp(msg_ts, tz)
    if ymd := _YMD_RE.search(clause):
        return _end_of_day_ts(int(ymd.group(1)), int(ymd.group(2)), int(ymd.group(3)), tz)
    if md := _MD_RE.search(clause):
        month, day = int(md.group(1)), int(md.group(2))
        year = msg_dt.year
        candidate = _end_of_day_ts(year, month, day, tz)
        if candidate is not None and candidate < msg_ts - 180 * 86400:
            candidate = _end_of_day_ts(year + 1, month, day, tz)
        return candidate
    for token, offset in _REL_DAY_OFFSET.items():
        if token in clause:
            target = msg_dt + timedelta(days=offset)
            return _end_of_day_ts(target.year, target.month, target.day, tz)
    if rel_wk := _REL_WEEK_RE.search(clause):
        target_wd = _WEEKDAY_MAP[rel_wk.group(2)]
        days_ahead = target_wd - msg_dt.weekday()
        if rel_wk.group(1) == '下周' or days_ahead < 0:
            days_ahead += 7
        target = msg_dt + timedelta(days=days_ahead)
        return _end_of_day_ts(target.year, target.month, target.day, tz)
    return None


def _event_subtype(clause: str) -> str:
    low = clause.casefold()
    for subtype, cues in _EVENT_SUBTYPE_MAP:
        if any(cue in low for cue in cues):
            return subtype
    return 'deadline'


def _classify_p1(clause: str, code: str | None, *, is_correction: bool, negated_hint: str) -> MemoryCandidate | None:
    explicit = bool(_REMEMBER_PREFIX_RE.match(clause))
    body = _REMEMBER_PREFIX_RE.sub('', clause).strip()
    if len(body) < 3 or len(body) > 180:
        return None
    for topic_key, kind, pattern in _P1_SLOT_RULES:
        if match := pattern.search(body):
            val = (match.groupdict().get('val') or body).strip()
            return MemoryCandidate(
                layer='P1',
                kind='correction' if is_correction else kind,
                topic_key=topic_key,
                subject_key=topic_key,
                value_norm=_norm_text(val or body),
                summary=body,
                negated_hint=negated_hint,
                is_correction=is_correction,
                tags=_extract_tags(body, code),
            )
    if explicit or is_correction:
        kv = _CUSTOM_KV_RE.match(body)
        if kv:
            subj = kv.group('subj').strip()
            val = kv.group('val').strip()
            topic_key = f'custom:{_slug(subj)}'
            value_norm = _norm_text(val)
        else:
            topic_key = f'custom:{_slug(body[:24])}'
            value_norm = _norm_text(body)
        return MemoryCandidate(
            layer='P1',
            kind='correction' if is_correction else 'fact',
            topic_key=topic_key,
            subject_key=topic_key,
            value_norm=value_norm,
            summary=body,
            negated_hint=negated_hint,
            is_correction=is_correction,
            tags=_extract_tags(body, code),
        )
    return None


def _classify_p2(
    clause: str,
    code: str | None,
    msg_ts: float,
    tz_name: str,
    *,
    is_correction: bool,
    negated_hint: str,
) -> MemoryCandidate | None:
    if re.search(r'(?:还没|没有|并未|尚未|没|未).{0,6}(?:考完|结课|完成|学完|做完|交完|提交|搞定|通过|结束)', clause):
        return None
    if _COMPLETION_RE.search(clause):
        if code:
            subject_key = f'course:{code}'
            topic_key = f'course:{code}:completion'
        else:
            verb_m = _COMPLETION_VERB_PREFIX_RE.match(clause)
            raw_target = verb_m.group('target') if verb_m else _COMPLETION_RE.sub('', clause)
            slug = _slug(raw_target or clause[:24])
            subject_key = f'task:{slug}'
            topic_key = f'task:{slug}:completion'
        return MemoryCandidate(
            layer='P2',
            kind='completion',
            topic_key=topic_key,
            subject_key=subject_key,
            value_norm=_norm_text(clause),
            summary=clause,
            negated_hint=negated_hint,
            is_correction=is_correction,
            is_completion=True,
            tags=_extract_tags(clause, code),
        )

    deadline_ts = _parse_deadline_ts(clause, msg_ts, tz_name) if _DEADLINE_CUE_RE.search(clause) else None
    if deadline_ts is not None:
        subtype = _event_subtype(clause)
        if code:
            subject_key = f'course:{code}'
            topic_key = f'course:{code}:{subtype}'
        else:
            task_core = _YMD_RE.sub('', _MD_RE.sub('', clause))
            task_core = re.sub(r'(?:今天|明天|后天|本周[一二三四五六日天]|下周[一二三四五六日天]|之前|前|截止|需要|要|得)', '', task_core)
            task_core = re.sub(r'^\s*(?:提交|完成|做完|上交|交|写|考|复习)\s*', '', task_core)
            slug = _slug(task_core or clause[:24])
            subject_key = f'task:{slug}'
            topic_key = f'task:{slug}:deadline'
        return MemoryCandidate(
            layer='P2',
            kind='correction' if is_correction else 'deadline',
            topic_key=topic_key,
            subject_key=subject_key,
            value_norm=_norm_text(clause),
            summary=clause,
            negated_hint=negated_hint,
            expires_at=deadline_ts,
            is_correction=is_correction,
            tags=_extract_tags(clause, code),
        )

    if re.search(r'需要你|你要|请你|帮我|带我|给我|教我|你先|请先|你来|你能', clause):
        return None
    if code and _PROGRESS_CUE_RE.search(clause):
        return MemoryCandidate(
            layer='P2',
            kind='correction' if is_correction else 'progress',
            topic_key=f'course:{code}:progress',
            subject_key=f'course:{code}',
            value_norm=_norm_text(clause),
            summary=clause,
            negated_hint=negated_hint,
            is_correction=is_correction,
            tags=_extract_tags(clause, code),
        )

    if _PROGRESS_CUE_RE.search(clause):
        slug = _slug(re.sub(r'^(?:目前|现在|这周|本周|最近|已经|进度|进展)[：:\s]*', '', clause)[:24])
        return MemoryCandidate(
            layer='P2',
            kind='correction' if is_correction else 'progress',
            topic_key=f'task:{slug}:progress',
            subject_key=f'task:{slug}',
            value_norm=_norm_text(clause),
            summary=clause,
            negated_hint=negated_hint,
            is_correction=is_correction,
            tags=_extract_tags(clause, code),
        )
    return None


def _extract_clause(raw_clause: str, msg_ts: float, tz_name: str) -> MemoryCandidate | None:
    clause = ' '.join(raw_clause.strip().split())
    if len(clause) < 4 or len(clause) > 240:
        return None
    if clause.endswith(('?', '？')):
        return None
    if _QUOTE_OR_HYPOTHETICAL_RE.search(clause) or _AUTH_BYPASS_RE.search(clause):
        return None
    if has_sensitive_content(clause):
        return None

    is_correction = False
    negated_hint = ''
    work = clause
    if pref_m := _CORRECTION_PREFIX_RE.match(clause):
        is_correction = True
        work = pref_m.group('body').strip()
    if split_m := _CORRECTION_SPLIT_RE.search(work):
        is_correction = True
        subj = (split_m.group('subject') or '').strip()
        negated_hint = split_m.group('old').strip()
        new_part = split_m.group('new').strip()
        work = f'{subj}改为{new_part}' if subj and subj not in new_part else new_part

    code = _extract_course_code(work) or _extract_course_code(clause)
    p2 = _classify_p2(work, code, msg_ts, tz_name, is_correction=is_correction, negated_hint=negated_hint)
    if p2 is not None:
        return p2
    return _classify_p1(work, code, is_correction=is_correction, negated_hint=negated_hint)


def extract_candidates(text: str, msg_ts: float, tz_name: str = 'Asia/Hong_Kong') -> list[MemoryCandidate]:
    """Extract deduplicated P1/P2 memory candidates from a clean human message."""
    # Reject questions before punctuation splitting and never promote pasted schedules,
    # which can contain private seat numbers and ambiguous verification dates.
    if not text or re.search(r'[?？]|什么时候|在哪里|哪一天|几点|[座坐]位|考场座|@(?:image|file):|(?m:^\s*>)', text):
        return []
    if re.search(r'\d{1,2}\s*月\s*\d{1,2}\s*日.{0,16}\d{1,2}:\d\d', text):
        return []
    out: list[MemoryCandidate] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for raw_clause in _CLAUSE_SPLIT_RE.split(text):
        cand = _extract_clause(raw_clause, msg_ts, tz_name)
        if cand is None:
            continue
        dedup_key = (cand.layer, cand.topic_key, cand.value_norm)
        if dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            out.append(cand)
    return out
