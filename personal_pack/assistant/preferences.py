"""Owner feedback, not transcripts. Only fixed presentation choices can cross profiles."""

import hashlib
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

# Anchored, intentionally small grammar: a quotation, question, one-off task, or an
# authorization request must never be promoted to a standing instruction.
_CHOICES = {
    'brief': ('length', '简短回答', r'(?:回复|回答|说话)?(?:尽量)?(?:简短|简洁|短|精简)(?:回答|回复|点|一点|一些)?|(?:不要|别)(?:再)?(?:写|说|回复|回答)?(?:那么|这么|太)?长(?:篇大论)?'),
    'detail': ('length', '多解释细节', r'(?:回复|回答|解释)?(?:详细|具体|多解释细节)(?:回答|回复|点|一点|一些)?'),
    'first': ('order', '先给结论', r'先(?:给|说|讲)(?:我)?(?:结论|答案|重点)'),
    'example': ('teaching', '先举例，再讲公式', r'(?:讲题|讲数学|教学)?先(?:举例|讲例子)(?:，?再(?:讲|说|给)公式)?'),
    'step': ('teaching', '一次只讲一步', r'一次(?:只)?讲(?:一步|一个知识点)'),
    'next': ('training', '训练只说下一组', r'(?:训练时?)?只(?:告诉我|说|给我)下一组(?:做什么)?'),
    'quiet': ('tone', '不说客套话', r'(?:别|不要|不用)(?:再)?(?:说)?客套(?:话)?'),
}
_GLOBAL = r'(?:所有|全部|每个)(?:机器人|助手|助理|bots?)都?'
_PREFIX = re.compile(rf'(?P<before>{_GLOBAL})?(?P<future>以后|今后|往后|记住|默认)?(?P<after>{_GLOBAL})?都?(?:请|要)?')
_CLEAR = re.compile(rf'(?:请)?(?:忘掉|忘记|撤销|取消|清除|删除)(?P<scope>{_GLOBAL}|全局)?(?:的)?(?:上次|上一条|刚才|刚刚|这个|这条|最后一条)(?:的)?(?:要求|偏好|习惯|设置|调整)')
_QUERY = re.compile(r'(?:你)?(?:记住了|记得|调整了|改了|学会了|有哪些|查看|列出)(?:我|我的|哪些|什么|了|的|当前)*(?:偏好|习惯)(?:有哪些|是什么)?[?？]?')
_LABEL = {True: '所有助理', False: '仅本助理'}


def _parse(text: str) -> tuple[str, bool, str]:
    if len(text) > 60 or '\n' in text:
        return '', False, ''
    line = re.sub(r'[ \t，,]', '', text.lower().strip().rstrip('。！!'))
    if _QUERY.fullmatch(line):
        return 'show', False, ''
    if clear := _CLEAR.fullmatch(line):
        return 'undo', bool(clear['scope']), ''
    match = _PREFIX.match(line)
    shared = bool(match['before'] or match['after'])
    body = line[match.end():]
    for code, (_, _, pattern) in _CHOICES.items():
        if re.fullmatch(pattern, body):
            return ('set' if match['future'] else 'signal'), shared, code
    return '', False, ''


def _change(db, action: str, code: str, shared: bool, event: str, now: int) -> str:
    if not db.execute('INSERT OR IGNORE INTO events VALUES (?,?)', (event, now)).rowcount:
        return ''
    db.execute('DELETE FROM events WHERE rowid NOT IN (SELECT rowid FROM events ORDER BY rowid DESC LIMIT 256)')
    scope = _LABEL[shared]
    if action == 'undo':
        row = db.execute('SELECT rowid,choice FROM history ORDER BY rowid DESC LIMIT 1').fetchone()
        db.execute('DELETE FROM signals')
        if not row:
            return f'{scope}没有可撤销的明确偏好。'
        db.execute('DELETE FROM history WHERE rowid=?', (row[0],))
        return f'已撤销“{_CHOICES[row[1]][1]}”（{scope}），按当前列表执行。'
    key, label, _ = _CHOICES[code]
    if action == 'signal':
        db.execute('DELETE FROM signals WHERE created < ?', (now - 14 * 86400,))
        if db.execute('INSERT OR IGNORE INTO signals VALUES (?,?)', (code, now)).rowcount:
            return ''
        db.execute('DELETE FROM signals WHERE choice=?', (code,))
        return f'用户多次要求“{label}”，本次照做。可简短提示说“以后{label}”即可记住；尚未保存。'
    db.execute('DELETE FROM signals WHERE choice=?', (code,))
    db.execute('INSERT INTO history VALUES (?,?,?)', (key, code, now))
    db.execute('DELETE FROM history WHERE rowid NOT IN (SELECT rowid FROM history ORDER BY rowid DESC LIMIT 64)')
    return f'已保存“{label}”（{scope}）。不要用其他记忆工具重复记录。'


def _state(home: Path, shared: bool, action: str, code: str, event: str) -> tuple[dict, str]:
    folder = home / 'personal-data'
    path = folder / ('shared-style.sqlite3' if shared else 'style.sqlite3')
    if folder.is_symlink() or path.is_symlink():
        raise ValueError('Unsafe preference location')
    if not action and not path.exists():
        return {}, ''
    folder.mkdir(mode=0o700, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0.25)) as db, db:
        if action:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS history (topic TEXT, choice TEXT, created INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS signals (choice TEXT PRIMARY KEY, created INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS events (digest TEXT PRIMARY KEY, created INTEGER)')
        note = _change(db, action, code, shared, event, int(time.time())) if action else ''
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history'").fetchone():
            return {}, note
        rows = db.execute('SELECT choice FROM history ORDER BY rowid')
        return {_CHOICES[c][0]: _CHOICES[c][1] for (c,) in rows if c in _CHOICES}, note


def style_note(root: Path, home: Path, text: str, turn_id: str) -> str:
    action, shared, code = _parse(text)
    event = hashlib.sha256(f'{home.name}:{turn_id}'.encode()).hexdigest()
    outputs = []
    for is_global, path in ((True, root), (False, home)):
        change = action if action in ('undo', 'set', 'signal') and shared == is_global else ''
        current, note = _state(path, is_global, change, code, event)
        if note:
            outputs.append(note)
        if current or action == 'show':
            outputs.append(_LABEL[is_global] + '：' + ('、'.join(current.values()) or '未另设表达习惯'))
    return ' '.join(outputs)
