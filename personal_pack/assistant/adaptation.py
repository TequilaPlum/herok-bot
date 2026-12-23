"""Profile-private, decaying feedback adaptation. Never stores raw user text or overrides explicit rules."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import stat
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from personal_pack.assistant.preferences import _CHOICES as _PREF_CHOICES
from personal_pack.assistant.preferences import _parse as _parse_explicit_pref

PROMOTE_THRESHOLD = 2
MAX_REINFORCE_COUNT = 6
SIGNAL_TTL_SECONDS = 3 * 86400
SIGNAL_MAX_GAP_TURNS = 10
BASE_ADAPT_TTL_SECONDS = 7 * 86400
STEP_ADAPT_TTL_SECONDS = 3 * 86400
MAX_ADAPT_TTL_SECONDS = 14 * 86400
FADE_WINDOW_SECONDS = 2 * 86400
EVENT_TTL_SECONDS = 14 * 86400
MAX_EVENTS = 256
MAX_INPUT_CHARS = 64
STORE_NAME = 'adaptation.sqlite3'
_SIDECARS = ('', '-wal', '-shm', '-journal')

_SCHEMA_STATEMENTS = (
    'CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL)',
    'CREATE TABLE IF NOT EXISTS signals ('
    'code TEXT PRIMARY KEY, slot TEXT NOT NULL, count INTEGER NOT NULL, '
    'updated_at INTEGER NOT NULL, last_turn_seq INTEGER NOT NULL)',
    'CREATE TABLE IF NOT EXISTS habits ('
    'slot TEXT PRIMARY KEY, code TEXT NOT NULL, count INTEGER NOT NULL, '
    'created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, expires_at INTEGER NOT NULL)',
    'CREATE TABLE IF NOT EXISTS events ('
    'digest TEXT PRIMARY KEY, kind TEXT NOT NULL, code TEXT NOT NULL, created_at INTEGER NOT NULL)',
)


@dataclass(frozen=True)
class AdaptationSpec:
    code: str
    slot: str
    label: str
    pattern: re.Pattern[str]
    override_pattern: re.Pattern[str]
    blocked_pref_topics: frozenset[str] = frozenset()
    blocked_pref_choices: frozenset[str] = frozenset()


@dataclass(frozen=True)
class AdaptationRecord:
    code: str
    slot: str
    label: str
    count: int
    created_at: int
    updated_at: int
    expires_at: int
    fading: bool


@dataclass(frozen=True)
class ParsedFeedback:
    action: str = ''
    code: str = ''


_LEAD = r'(?:以后|下次|这次|现在|先)?(?:请|麻烦|拜托)?(?:你)?'

ADAPTATIONS: dict[str, AdaptationSpec] = {
    'no_skip': AdaptationSpec(
        code='no_skip',
        slot='steps',
        label='不跳步，等用户算完再推进',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:(?:我|咱)(?:还)?没(?:算|想|写|做|看|推)完(?:呢|啊|呀|呐)?,)?'
            r'(?:先)?(?:别|不要|不用|勿)(?:老|总|再|直接)?跳(?:步|步骤|过程|着讲)(?:了|啊|呀)?'
            r'|(?:先)?(?:别|不要)(?:急着)?(?:跳步|跳步骤|往下跳|直接给下一步)'
            r'(?:,(?:我|咱)(?:还)?没(?:算|想|写|做)完(?:呢|啊|呀)?)?'
            r'|一步一步(?:来|讲|推),(?:先)?(?:别|不要)跳(?:步|步骤)?(?:了|啊|呀)?'
            r'|等我(?:先)?(?:算|想|做|写)完(?:再(?:往下)?(?:讲|说|推|继续))?(?:,?(?:别|不要)跳(?:步|步骤)?)?'
            r')'
        ),
        override_pattern=re.compile(
            r'直接给(?:我)?完整(?:步骤|推导|过程)|一次(?:性)?把步骤(?:写|讲)完|不用等我算|直接算到底|跳到最后'
        ),
    ),
    'slow_down': AdaptationSpec(
        code='slow_down',
        slot='pacing',
        label='放慢讲解节奏，拆小步推进',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:刚才|现在)?(?:讲|说|教|推|过)(?:得|的)?(?:有点)?太快(?:了|啦|吧)?'
            r'(?:,(?:稍微|稍)?(?:讲|说|放)?慢(?:一点|一些|点)(?:啊|吧)?)?'
            r'|(?:节奏)?太快(?:了|啦)?,(?:请)?(?:你)?(?:讲|说|放)?慢(?:一点|一些|点)(?:讲|说)?'
            r'|(?:稍微|稍)?(?:把节奏)?(?:讲|说|放)慢(?:一点|一些|点)(?:讲|说)?'
            r'(?:,(?:我)?(?:有点)?(?:没跟上|跟不上)(?:了)?)?'
            r'|(?:我)?(?:有点)?(?:没跟上|跟不上)(?:了|啊)?,(?:你)?(?:讲|说|放)慢(?:一点|一些|点)'
            r'|(?:讲解|说话)?节奏(?:有点)?太快(?:了)?(?:,放慢(?:一点|点))?'
            r')'
        ),
        override_pattern=re.compile(r'快点讲完|快速过一遍|加快节奏|赶时间.*快讲|一次性快速讲'),
    ),
    'less_at_once': AdaptationSpec(
        code='less_at_once',
        slot='density',
        label='控制单轮信息量，不要一次讲太多',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:别|不要|不用|勿)(?:老|总|再)?(?:一下(?:子)?|一次(?:性)?|一口气|单次|一轮)(?:就)?'
            r'(?:讲|说|给|塞|发|写|抛|列)(?:这么|那么|太)多(?:内容|东西|知识点|信息)?(?:了|啊|呀)?'
            r'|(?:一下(?:子)?|一次(?:性)?|一口气)(?:讲|说|给|塞|写)(?:得)?太多(?:了|啦)?'
            r'(?:,一次(?:只)?(?:讲|说)(?:一点|一个点))?'
            r'|(?:内容|信息量?)太多(?:了)?,(?:不要|别)(?:一下(?:子)?|一次)(?:讲|说)(?:这么|那么|太)多'
            r'|太多了,一次(?:只)?(?:讲|说|给)(?:一点|一个点)'
            r')'
        ),
        override_pattern=re.compile(
            r'详细(?:完整|展开|讲完|解释)|一次性?(?:全部|完整|都)(?:讲完|列出|说完|给齐)'
            r'|完整列出(?:所有|全部)|全部一次性|讲透|彻底讲清|完整推一遍|从头到尾推|完整推算|全过程推一遍'
        ),
        blocked_pref_topics=frozenset({'length'}),
        blocked_pref_choices=frozenset({'brief', 'detail', 'step'}),
    ),
    'no_retell': AdaptationSpec(
        code='no_retell',
        slot='retell',
        label='不要求用户复述',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:别|不要|不用|勿)(?:老|老是|总|总是|每次都?|动不动就?|再)?'
            r'(?:让|要|叫|逼|考)我(?:用自己的话)?(?:去)?复述(?:一遍|一下|理解)?(?:了|啊|呀)?'
            r'|(?:我)?不想复述(?:了)?(?:,(?:别|不要|不用)(?:老|总)?让我复述(?:了)?)?'
            r')'
        ),
        override_pattern=re.compile(r'让我复述|考考我(?:能不能)?复述|听我复述|我复述一遍你(?:听|看)'),
    ),
    'no_spoiler': AdaptationSpec(
        code='no_spoiler',
        slot='spoiler',
        label='先给提示，不直接给最终答案',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:先)?(?:别|不要|不用|勿)(?:直接|一下(?:子)?|马上|急着)?(?:给|说|告诉我|揭晓|剧透)'
            r'(?:最终|最后)?(?:答案|结果)(?:,(?:我自己|让我先)(?:算|想|做)(?:一下)?)?'
            r'|(?:我自己|让我先)(?:算|想|做)(?:一下)?,(?:先)?(?:别|不要)(?:直接)?(?:给|说)(?:答案|结果)'
            r'|给(?:个|点)提示就行,(?:先)?(?:别|不要)(?:直接)?给(?:答案|结果)'
            r')'
        ),
        override_pattern=re.compile(r'直接(?:给|说|告诉我)(?:最终)?(?:答案|结果|结论)|先(?:给|说)(?:结论|答案)'),
        blocked_pref_topics=frozenset({'order'}),
        blocked_pref_choices=frozenset({'first'}),
    ),
    'direct_point': AdaptationSpec(
        code='direct_point',
        slot='spoiler',
        label='少铺垫，直接说重点',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:别|不要|少)(?:老|总)?(?:绕圈子|铺垫(?:这么多|太多)?)(?:了)?'
            r'(?:,直接(?:说|讲|给)(?:重点|核心|关键))?'
            r'|少铺垫,直接(?:说|讲|给)(?:重点|关键)'
            r')'
        ),
        override_pattern=re.compile(r'从头(?:详细)?讲|先铺垫背景|把来龙去脉讲清楚|先别给结论'),
        blocked_pref_topics=frozenset({'order'}),
        blocked_pref_choices=frozenset({'first'}),
    ),
    'more_detail': AdaptationSpec(
        code='more_detail',
        slot='density',
        label='适当展开关键细节，别太简略',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:刚才)?(?:讲|说|写|解释)(?:得|的)?太(?:简略|笼统|粗略)(?:了|啦)?'
            r'(?:,(?:稍微)?(?:展开|具体|细)(?:讲讲|说说|一点))?'
            r'|太(?:简略|笼统)了,(?:展开|具体|细)(?:讲讲|说说|讲一点)'
            r')'
        ),
        override_pattern=re.compile(r'简短(?:回答|说|点)|一句话(?:说清|概括)|长话短说|只说结论'),
        blocked_pref_topics=frozenset({'length'}),
        blocked_pref_choices=frozenset({'brief', 'detail', 'next'}),
    ),
    'example_first': AdaptationSpec(
        code='example_first',
        slot='concrete',
        label='先用具体小例子说明，少空讲概念',
        pattern=re.compile(
            rf'{_LEAD}(?:'
            r'(?:讲得)?太抽象(?:了|啦)?,(?:先)?(?:举|给|讲)个(?:具体)?例子(?:说说|吧)?'
            r'|(?:别|不要)(?:光|只)(?:讲|说)(?:抽象)?(?:概念|理论|定义),(?:先)?(?:举|给)个例子'
            r')'
        ),
        override_pattern=re.compile(r'不用举例|别举例了|直接给(?:公式|定义)|跳过例子'),
        blocked_pref_choices=frozenset({'example'}),
    ),
}

_GATEWAY_TS = re.compile(r'^\[\d{4}-\d{2}-\d{2}[T ][0-9:.\-+Z ]{1,28}\]\s*')
_AUTOMATED_HEADER = re.compile(
    r'^\s*(?:\[(?:cronjob|scheduled\s+job|system(?:\s+note)?|automation|notification|out-of-band|async\s+delegation'
    r'|prior\s+context|context|important:\s*background|your\s+active\s+task\s+list|planning\s+state\s+preserved|工作记忆)\b'
    r'|cronjob\s+response:|##\s*(?:context\s+recovery|user\s+messages\b))',
    re.IGNORECASE,
)
_QUOTE_OR_MARKUP = re.compile(r'["\'“”‘’「」『』《》`<>]|^\s*[-*#]')
_GLOBAL_SCOPE = re.compile(r'(?:所有|全部|每个|跨)(?:机器人|助手|助理|角色|profile|bots?)|全局', re.IGNORECASE)
_REPORTED_OR_META = re.compile(
    r'(?:有人|别人|旁人|老师|同学|朋友|同事|老板|客户|家长|学生|群里|网上|书上|文章|文档|提示词|系统|他|她|它)'
    r'(?:们)?(?:刚才|总|老|常|会|在|都)?(?:说|讲|写|提到|觉得|认为|要求|反馈|抱怨|问)'
    r'|(?:转述|引用|引述|原话|翻译|造句|举例说|比如说?|例如|好比|假设|假如|如果我?说|要是|当用户|意思|怎么说|什么叫)'
)
_QUESTION_FORM = re.compile(
    r'[?？]|(?:吗|呢|么|好不好|行不行|对不对|是不是|要不要)$|(?:是不是|要不要|能不能|可不可以|为什么|怎么)'
)
_SENSITIVE_OR_SYSTEM = re.compile(
    r'(?:cron|schedule|heartbeat|webhook|daemon|定时|每天|每日|每周|每月|每小时|每隔|提醒我|闹钟|排程|后台任务|新任务)'
    r'|(?:授权|审批|批准|免审|权限|跳过确认|不用确认|自动执行|直接执行|执行命令|sudo|chmod|rm\b|删除文件|外发|付款|转账|购买|提交代码|git\b|ssh\b|vps\b)'
    r'|(?:密码|口令|密钥|私钥|公钥|token|api[_-]?key|secret|cookie|bearer|身份证|手机号|电话|邮箱|地址|银行卡|卡号|账号|薪资|工资|存款|病历)'
    r'|(?:https?://|www\.|@\w|\d{4,}|[/\\][\w.-]+[/\\])',
    re.IGNORECASE,
)
_LEARNED_QUAL = r'(?:临时|学到的|学会的|学习到的|学的|学习的)'
_QUERY = re.compile(
    r'(?:请|帮我)?(?:你)?(?:现在|当前|目前)?'
    r'(?:记住了|记得|调整了|改了|学会了|学到了|学习了|学了|适应了|有哪些|有什么|查看|列出|看看)'
    rf'(?:我|我的|哪些|什么|了|的|当前|目前|临时|本角色|{_LEARNED_QUAL})*(?:表达)?'
    rf'(?:临时适应|适应习惯|临时习惯|临时调整|习惯|适应|{_LEARNED_QUAL}偏好)'
    r'(?:有哪些|是什么|吗|呢)?[?？]?'
)
_CLEAR_ALL = re.compile(
    r'(?:请|帮我)?(?:'
    r'(?:清除|清空|重置)(?:本角色|当前|你)?(?:所有|全部)?(?:的)?'
    rf'{_LEARNED_QUAL}?(?:表达)?(?:习惯|调整|适应|临时偏好)'
    r'|(?:删除|忘掉|忘记|取消)(?:本角色|当前|你)?(?:所有|全部)(?:的)?'
    rf'{_LEARNED_QUAL}?(?:表达)?(?:习惯|调整|适应)'
    r')'
)
_UNDO = re.compile(
    r'(?:请|帮我)?(?:撤销|取消|忘掉|忘记|删除)(?:本角色|当前|你)?'
    r'(?:上次|上一条|刚才|刚刚|这个|这条|最后一条)?(?:的)?'
    rf'(?:{_LEARNED_QUAL}(?:表达)?(?:习惯|偏好|调整|设置|适应)|(?:表达)?(?:习惯|调整|临时适应))'
)
_NEGATED_BEFORE = re.compile(r'(?:别|不要|不用|勿|不想|无需|不必)[^，,。！？!?;；]{0,6}$')
_CLAUSE_SPLIT = re.compile(r'[，,。！？!?;；\n\r]+')


def _normalize_clauses(text: str) -> str:
    body = text.strip().rstrip('。！!～~…')
    body = re.sub(r'[，,；;、]+', ',', body)
    return re.sub(r'[ \t]+', '', body.lower()).strip(',')


def _strip_gateway_timestamp(text: str) -> str:
    return _GATEWAY_TS.sub('', text, count=1)


def is_automated_turn_text(text: str) -> bool:
    if not isinstance(text, str):
        return True
    cleaned = _strip_gateway_timestamp(text.strip())
    return bool(_AUTOMATED_HEADER.match(cleaned))


def parse_feedback(text: str) -> ParsedFeedback:
    if not isinstance(text, str) or is_automated_turn_text(text):
        return ParsedFeedback()
    unwrapped = _strip_gateway_timestamp(text.strip())
    if '\n' in unwrapped or '\r' in unwrapped:
        return ParsedFeedback()
    raw = unwrapped.strip()
    if not raw or len(raw) > MAX_INPUT_CHARS or _QUOTE_OR_MARKUP.search(raw):
        return ParsedFeedback()
    compact_no_comma = re.sub(r'[ \t，,、；;：:]', '', raw.lower().rstrip('。！!～~…'))
    if _GLOBAL_SCOPE.search(compact_no_comma) or _REPORTED_OR_META.search(raw) or _SENSITIVE_OR_SYSTEM.search(raw):
        return ParsedFeedback()
    if _QUERY.fullmatch(compact_no_comma):
        return ParsedFeedback(action='query')
    if _QUESTION_FORM.search(raw):
        return ParsedFeedback()
    if _CLEAR_ALL.fullmatch(compact_no_comma):
        return ParsedFeedback(action='clear')
    if _UNDO.fullmatch(compact_no_comma):
        return ParsedFeedback(action='undo')
    pref_action, _, _ = _parse_explicit_pref(raw)
    if pref_action in ('set', 'signal', 'undo', 'show'):
        return ParsedFeedback()
    normalized = _normalize_clauses(raw)
    for code, spec in ADAPTATIONS.items():
        if spec.pattern.fullmatch(normalized):
            return ParsedFeedback(action='feedback', code=code)
    return ParsedFeedback()


def _clause_matches_override(text: str, pattern: re.Pattern[str]) -> bool:
    for clause in _CLAUSE_SPLIT.split(text):
        if not clause:
            continue
        match = pattern.search(clause)
        if match and not _NEGATED_BEFORE.search(clause[:match.start()]):
            return True
    return False


def current_turn_overrides(text: str) -> frozenset[str]:
    if not isinstance(text, str) or not text.strip():
        return frozenset()
    direct = parse_feedback(text)
    direct_code = direct.code if direct.action == 'feedback' else ''
    matched = {
        code
        for code, spec in ADAPTATIONS.items()
        if code != direct_code and _clause_matches_override(text, spec.override_pattern)
    }
    pref_action, _, pref_code = _parse_explicit_pref(text.strip())
    if pref_action in ('set', 'signal') and pref_code in _PREF_CHOICES:
        pref_topic = _PREF_CHOICES[pref_code][0]
        for code, spec in ADAPTATIONS.items():
            if pref_topic in spec.blocked_pref_topics or pref_code in spec.blocked_pref_choices:
                matched.add(code)
    return frozenset(matched)


def verify_home_dir(home: Path) -> Path:
    if not isinstance(home, Path):
        home = Path(home)
    if not home.is_absolute() or '..' in home.parts:
        raise ValueError('Adaptation home must be an absolute normalized path')
    root = home.parent.parent if home.parent.name == 'profiles' else home
    for directory in (home, home.parent, root):
        if directory.is_symlink():
            raise ValueError('Unsafe symlink in profile hierarchy')
    try:
        st = os.lstat(home)
    except OSError as exc:
        raise ValueError('Missing profile home directory') from exc
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError('Profile home is not a regular directory')
    return root


def verify_store_path(folder: Path, filename: str) -> Path:
    if folder.is_symlink():
        raise ValueError('Unsafe symlink on personal-data directory')
    if folder.exists() and not stat.S_ISDIR(os.lstat(folder).st_mode):
        raise ValueError('personal-data is not a directory')
    target = folder / filename
    for suffix in _SIDECARS:
        candidate = folder / (filename + suffix)
        if candidate.is_symlink():
            raise ValueError('Unsafe symlink on sqlite store')
        if candidate.exists():
            st = os.lstat(candidate)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
                raise ValueError('Unsafe linked or non-regular sqlite store')
    return target


def _ensure_private_file(folder: Path, db_path: Path) -> None:
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not stat.S_ISDIR(os.lstat(folder).st_mode):
        raise ValueError('Unsafe personal-data directory after creation')
    flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(db_path, flags, 0o600)
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or fst.st_nlink > 1:
            raise ValueError('Unsafe linked adaptation database file')
    finally:
        os.close(fd)


def _read_pref_file(folder: Path, filename: str) -> dict[str, str]:
    db_path = verify_store_path(folder, filename)
    if not db_path.exists():
        return {}
    with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
        has_table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='history'"
        ).fetchone()
        if not has_table:
            return {}
        rows = db.execute('SELECT choice FROM history ORDER BY rowid').fetchall()
    return {_PREF_CHOICES[c][0]: c for (c,) in rows if c in _PREF_CHOICES}


def active_explicit_preferences(home: Path) -> tuple[frozenset[str], frozenset[str]]:
    """Read explicit preferences.py settings (global + local) without mutating anything."""
    root = verify_home_dir(home)
    merged: dict[str, str] = {}
    merged.update(_read_pref_file(root / 'personal-data', 'shared-style.sqlite3'))
    merged.update(_read_pref_file(home / 'personal-data', 'style.sqlite3'))
    return frozenset(merged.keys()), frozenset(merged.values())


def is_blocked_by_preferences(code: str, pref_topics: frozenset[str], pref_choices: frozenset[str]) -> bool:
    spec = ADAPTATIONS.get(code)
    if not spec:
        return True
    return bool((spec.blocked_pref_topics & pref_topics) or (spec.blocked_pref_choices & pref_choices))


def _next_seq(db: sqlite3.Connection) -> int:
    row = db.execute("SELECT value FROM meta WHERE key='turn_seq'").fetchone()
    seq = (int(row[0]) if row else 0) + 1
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('turn_seq', ?)", (seq,))
    return seq


def _prune_runtime(db: sqlite3.Connection, now: int, seq: int) -> None:
    db.execute('DELETE FROM habits WHERE expires_at <= ?', (now,))
    db.execute(
        'DELETE FROM signals WHERE updated_at <= ? OR (? - last_turn_seq) > ?',
        (now - SIGNAL_TTL_SECONDS, seq, SIGNAL_MAX_GAP_TURNS),
    )
    db.execute('DELETE FROM events WHERE created_at <= ?', (now - EVENT_TTL_SECONDS,))
    db.execute(
        f'DELETE FROM events WHERE rowid NOT IN (SELECT rowid FROM events ORDER BY rowid DESC LIMIT {MAX_EVENTS})'
    )


def _apply_feedback(
    db: sqlite3.Connection,
    code: str,
    now: int,
    seq: int,
    pref_topics: frozenset[str],
    pref_choices: frozenset[str],
) -> tuple[str, str]:
    if is_blocked_by_preferences(code, pref_topics, pref_choices):
        return 'suppressed', code
    spec = ADAPTATIONS[code]
    existing = db.execute(
        'SELECT count, created_at FROM habits WHERE slot = ? AND code = ? AND expires_at > ?',
        (spec.slot, code, now),
    ).fetchone()
    if existing:
        count = min(int(existing[0]) + 1, MAX_REINFORCE_COUNT)
        ttl = min(MAX_ADAPT_TTL_SECONDS, BASE_ADAPT_TTL_SECONDS + (count - PROMOTE_THRESHOLD) * STEP_ADAPT_TTL_SECONDS)
        db.execute(
            'UPDATE habits SET count = ?, updated_at = ?, expires_at = ? WHERE slot = ?',
            (count, now, now + ttl, spec.slot),
        )
        db.execute('DELETE FROM signals WHERE slot = ?', (spec.slot,))
        return 'adapt', code
    sig = db.execute('SELECT count FROM signals WHERE code = ?', (code,)).fetchone()
    db.execute('DELETE FROM signals WHERE slot = ? AND code != ?', (spec.slot, code))
    new_count = (int(sig[0]) if sig else 0) + 1
    if new_count < PROMOTE_THRESHOLD:
        db.execute(
            'INSERT OR REPLACE INTO signals(code, slot, count, updated_at, last_turn_seq) VALUES (?, ?, ?, ?, ?)',
            (code, spec.slot, new_count, now, seq),
        )
        return 'single', code
    db.execute('DELETE FROM signals WHERE slot = ?', (spec.slot,))
    db.execute(
        'INSERT OR REPLACE INTO habits(slot, code, count, created_at, updated_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)',
        (spec.slot, code, new_count, now, now, now + BASE_ADAPT_TTL_SECONDS),
    )
    return 'adapt', code


def _apply_undo(db: sqlite3.Connection, now: int) -> tuple[str, str]:
    row = db.execute(
        'SELECT slot, code FROM habits WHERE expires_at > ? ORDER BY updated_at DESC, rowid DESC LIMIT 1',
        (now,),
    ).fetchone()
    if row:
        db.execute('DELETE FROM habits WHERE slot = ?', (row[0],))
        db.execute('DELETE FROM signals')
        return 'undo', str(row[1])
    had_signals = db.execute('DELETE FROM signals').rowcount
    return ('undo_signal' if had_signals else 'undo_empty'), ''


def _apply_clear(db: sqlite3.Connection, now: int) -> tuple[str, str]:
    removed = db.execute('DELETE FROM habits WHERE expires_at > ?', (now,)).rowcount
    db.execute('DELETE FROM habits')
    removed += db.execute('DELETE FROM signals').rowcount
    return ('clear' if removed else 'clear_empty'), ''


def _fetch_active_records(
    db: sqlite3.Connection,
    now: int,
    pref_topics: frozenset[str],
    pref_choices: frozenset[str],
) -> list[AdaptationRecord]:
    has_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='habits'"
    ).fetchone()
    if not has_table:
        return []
    rows = db.execute(
        'SELECT code, slot, count, created_at, updated_at, expires_at FROM habits '
        'WHERE expires_at > ? ORDER BY created_at, rowid',
        (now,),
    ).fetchall()
    records: list[AdaptationRecord] = []
    for code, slot, count, created_at, updated_at, expires_at in rows:
        if code not in ADAPTATIONS or is_blocked_by_preferences(code, pref_topics, pref_choices):
            continue
        records.append(
            AdaptationRecord(
                code=code,
                slot=slot,
                label=ADAPTATIONS[code].label,
                count=int(count),
                created_at=int(created_at),
                updated_at=int(updated_at),
                expires_at=int(expires_at),
                fading=(int(expires_at) - now) <= FADE_WINDOW_SECONDS,
            )
        )
    return records


def _format_active(records: list[AdaptationRecord], overrides: frozenset[str], exclude_slot: str = '') -> str:
    visible = [r for r in records if r.code not in overrides and r.slot != exclude_slot]
    if not visible:
        return ''
    items = [f'{r.label}（临近衰减）' if r.fading else r.label for r in visible]
    return '本角色临时适应（自动按时间衰减）：' + '；'.join(items) + '。'


_NOTE_TAIL = '本轮明确指令与显式偏好优先，勿写入记忆或开启定时任务。'


def _render_query(_code: str, records: list[AdaptationRecord], _overrides: frozenset[str]) -> str:
    if not records:
        return '本角色当前没有已学习的临时适应习惯。'
    items = '；'.join(f'{r.label}（临近衰减）' if r.fading else r.label for r in records)
    return f'本角色当前临时适应习惯：{items}（按时间衰减，可说“撤销临时习惯”或“清除学会的习惯”移除）。'


def _render_undo(code: str, records: list[AdaptationRecord], overrides: frozenset[str]) -> str:
    label = ADAPTATIONS[code].label if code in ADAPTATIONS else code
    rest = _format_active(records, overrides)
    return ' '.join(filter(None, (f'已撤销本角色临时习惯“{label}”。', rest)))


def _render_undo_signal(_code: str, records: list[AdaptationRecord], overrides: frozenset[str]) -> str:
    rest = _format_active(records, overrides)
    return ' '.join(filter(None, ('已清除本角色待确认的反馈记录。', rest)))


def _render_single(code: str, records: list[AdaptationRecord], overrides: frozenset[str]) -> str:
    if code not in ADAPTATIONS:
        return _render_active(code, records, overrides)
    spec = ADAPTATIONS[code]
    single = f'本轮反馈即时调整（仅当轮生效，尚未记为角色习惯）：{spec.label}。'
    rest = _format_active(records, overrides, exclude_slot=spec.slot)
    return ' '.join(filter(None, (single, rest, _NOTE_TAIL)))


def _render_active(_code: str, records: list[AdaptationRecord], overrides: frozenset[str]) -> str:
    active = _format_active(records, overrides)
    return f'{active} {_NOTE_TAIL}' if active else ''


_OUTCOME_RENDERERS = {
    'query': _render_query,
    'undo': _render_undo,
    'undo_signal': _render_undo_signal,
    'undo_empty': lambda _c, _r, _o: '本角色当前没有可撤销的临时适应习惯。',
    'clear': lambda _c, _r, _o: '已清除本角色全部临时适应习惯。',
    'clear_empty': lambda _c, _r, _o: '本角色当前没有已学习的临时适应习惯。',
    'single': _render_single,
    'suppressed': _render_active,
    'adapt': _render_active,
    'noop': _render_active,
}


def _render_outcome(
    kind: str,
    code: str,
    records: list[AdaptationRecord],
    overrides: frozenset[str],
) -> str:
    renderer = _OUTCOME_RENDERERS.get(kind, _render_active)
    return renderer(code, records, overrides)


def _needs_write(db_path: Path, parsed: ParsedFeedback) -> bool:
    if parsed.action == 'query':
        return False
    if parsed.action == 'feedback':
        return True
    if parsed.action in ('undo', 'clear'):
        return db_path.exists()
    if not db_path.exists():
        return False
    with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
        has_signals = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='signals'"
        ).fetchone()
        return bool(has_signals and db.execute('SELECT 1 FROM signals LIMIT 1').fetchone())


_EMPTY_STORE_KINDS = {
    'query': 'query',
    'undo': 'undo_empty',
    'clear': 'clear_empty',
    '': 'noop',
}


def adaptation_note(home: Path, text: str, turn_id: str, *, now: int | None = None) -> str:
    """Return a profile-private turn adaptation note; safe only after the owner human gate."""
    verify_home_dir(home)
    if not isinstance(text, str) or is_automated_turn_text(text):
        return ''
    ts = int(time.time()) if now is None else int(now)
    pref_topics, pref_choices = active_explicit_preferences(home)
    parsed = parse_feedback(text)
    overrides = current_turn_overrides(text)
    folder = home / 'personal-data'
    db_path = verify_store_path(folder, STORE_NAME)

    if not db_path.exists() and parsed.action != 'feedback':
        return _render_outcome(_EMPTY_STORE_KINDS[parsed.action], '', [], overrides)

    if parsed.action == 'feedback' and is_blocked_by_preferences(parsed.code, pref_topics, pref_choices):
        if not db_path.exists():
            return ''

    if not _needs_write(db_path, parsed):
        with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
            records = _fetch_active_records(db, ts, pref_topics, pref_choices)
        kind = 'query' if parsed.action == 'query' else 'noop'
        return _render_outcome(kind, '', records, overrides)

    _ensure_private_file(folder, db_path)
    digest = hashlib.sha256(f'{home.name}:{turn_id}'.encode()).hexdigest()
    with closing(sqlite3.connect(db_path, timeout=0.25)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        for statement in _SCHEMA_STATEMENTS:
            db.execute(statement)
        prior = db.execute('SELECT kind, code FROM events WHERE digest = ?', (digest,)).fetchone()
        if prior:
            records = _fetch_active_records(db, ts, pref_topics, pref_choices)
            return _render_outcome(str(prior[0]), str(prior[1]), records, overrides)

        seq = _next_seq(db)
        _prune_runtime(db, ts, seq)
        handlers = {
            'feedback': lambda: _apply_feedback(db, parsed.code, ts, seq, pref_topics, pref_choices),
            'undo': lambda: _apply_undo(db, ts),
            'clear': lambda: _apply_clear(db, ts),
            'query': lambda: ('query', ''),
            '': lambda: ('noop', ''),
        }
        kind, code = handlers[parsed.action]()
        db.execute(
            'INSERT INTO events(digest, kind, code, created_at) VALUES (?, ?, ?, ?)',
            (digest, kind, code, ts),
        )
        records = _fetch_active_records(db, ts, pref_topics, pref_choices)
    return _render_outcome(kind, code, records, overrides)


def list_adaptations(home: Path, *, now: int | None = None) -> list[AdaptationRecord]:
    """Read active, non-expired, non-overridden temporary adaptations for a single profile."""
    verify_home_dir(home)
    ts = int(time.time()) if now is None else int(now)
    pref_topics, pref_choices = active_explicit_preferences(home)
    db_path = verify_store_path(home / 'personal-data', STORE_NAME)
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
        return _fetch_active_records(db, ts, pref_topics, pref_choices)


def undo_adaptation(home: Path, *, now: int | None = None) -> str | None:
    """Remove the most recently updated learned adaptation for this profile."""
    verify_home_dir(home)
    ts = int(time.time()) if now is None else int(now)
    db_path = verify_store_path(home / 'personal-data', STORE_NAME)
    if not db_path.exists():
        return None
    with closing(sqlite3.connect(db_path, timeout=0.25)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        has_table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='habits'"
        ).fetchone()
        if not has_table:
            return None
        kind, code = _apply_undo(db, ts)
    return code if kind == 'undo' else None


def clear_adaptations(home: Path, *, code: str | None = None) -> int:
    """Clear all learned adaptations (or a single enum code) for this profile."""
    verify_home_dir(home)
    db_path = verify_store_path(home / 'personal-data', STORE_NAME)
    if not db_path.exists():
        return 0
    with closing(sqlite3.connect(db_path, timeout=0.25)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        removed = 0
        for table in ('habits', 'signals'):
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                continue
            if code is None:
                removed += db.execute(f'DELETE FROM {table}').rowcount
            else:
                removed += db.execute(f'DELETE FROM {table} WHERE code = ?', (code,)).rowcount
    return removed
