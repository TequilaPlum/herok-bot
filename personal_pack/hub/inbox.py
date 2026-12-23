"""A read model of settled cron replies. Never drive the gateway or replay a turn."""
import hashlib
import json
import logging
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# Read the on-disk mailbox contract without loading an agent runtime in the worker.
DELIVERY_DIR_NAME = 'bot_live_delivery'

_SCHEMA = '''
CREATE TABLE IF NOT EXISTS settings (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), enabled INTEGER, start TEXT, end TEXT, timezone TEXT
);
INSERT OR IGNORE INTO settings VALUES(1,0,'22:00','08:00','Asia/Hong_Kong');
CREATE TABLE IF NOT EXISTS seen (profile TEXT, receipt TEXT, PRIMARY KEY(profile,receipt));
CREATE TABLE IF NOT EXISTS items (
 id TEXT PRIMARY KEY, profile TEXT, title TEXT, body TEXT, priority TEXT, created_at INTEGER,
 fingerprint TEXT, count INTEGER DEFAULT 1, read INTEGER DEFAULT 0, snoozed_until INTEGER
);
CREATE INDEX IF NOT EXISTS recent ON items(fingerprint,created_at);
CREATE TABLE IF NOT EXISTS devices (endpoint TEXT PRIMARY KEY, keys TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS outbox (
 item TEXT REFERENCES items(id) ON DELETE CASCADE,
 endpoint TEXT REFERENCES devices(endpoint) ON DELETE CASCADE,
 due INTEGER NOT NULL, attempts INTEGER DEFAULT 0, PRIMARY KEY(item,endpoint)
);
'''

_TITLES = {'morning-ai-podcast': 'AI 晨报', 'weekly-fitness-review': '每周运动复盘',
           'evening-fitness-checkin': '晚间运动打卡', 'canvas-proactive-check': 'Canvas 动态',
           'canvas-daily-ddl': '今日截止提醒', 'offer-daily-radar': '求职跟进'}


def profiles(root: Path) -> dict[str, Path]:
    result = {'default': root}
    directory = root / 'profiles'
    if directory.is_dir() and not directory.is_symlink():
        for p in sorted(directory.iterdir()):
            if (re.fullmatch(r'[\w-]+', p.name) and p.name != 'default' and not p.is_symlink()
                    and (p / 'profile.yaml').is_file()):
                result[p.name] = p
    return result


@contextmanager
def database(root: Path):
    directory = root / 'personal-data'
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / 'center.sqlite3'
    if directory.is_symlink() or path.is_symlink():
        raise ValueError('Unexpected symlink')
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=8)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        if not db.execute('PRAGMA user_version').fetchone()[0]:
            db.executescript('BEGIN IMMEDIATE;'+_SCHEMA+'PRAGMA user_version=1; COMMIT;')
        with db:
            yield db


def quiet(db) -> dict:
    prefs = dict(db.execute('SELECT enabled,start,end,timezone FROM settings').fetchone())
    return {**prefs, 'enabled': bool(prefs['enabled'])}


def muted(prefs: dict, now: int) -> bool:
    if not prefs['enabled']:
        return False
    minute = datetime.fromtimestamp(now, ZoneInfo(prefs['timezone'])).strftime('%H:%M')
    start, end = prefs['start'], prefs['end']
    return start <= minute < end if start < end else minute >= start or minute < end


def priority(name, text):
    if name == 'canvas-daily-ddl' or re.search(r'即将截止|今天截止|紧急|面试通知|urgent\b', text, re.I):
        return 'high'
    return 'low' if name in ('weekly-fitness-review', 'morning-ai-podcast') else 'normal'


def enqueue(db, item, due):
    db.execute('INSERT OR REPLACE INTO outbox(item,endpoint,due) SELECT ?,endpoint,? FROM devices', (item, due))


def add(db, profile, receipt, job, reply, timestamp, *, historical=False):
    if not db.execute('INSERT OR IGNORE INTO seen VALUES(?,?)', (profile, receipt)).rowcount:
        return
    body = reply.strip()
    digest = hashlib.sha256(json.dumps([profile, job, ' '.join(body.split())]).encode()).hexdigest()
    # Merge repeated snapshots, but keep tomorrow's identical reminder independent.
    if db.execute('UPDATE items SET count=count+1 WHERE fingerprint=? AND created_at BETWEEN ? AND ?',
                  (digest, timestamp-1800, timestamp)).rowcount:
        return
    item = uuid.uuid4().hex
    db.execute('''INSERT INTO items(id,profile,title,body,priority,created_at,fingerprint,read)
                  VALUES(?,?,?,?,?,?,?,?)''', (item, profile, _TITLES.get(job, job[:160]), body[:12000],
                                               priority(job, body), timestamp, digest, int(historical)))
    if not historical:
        enqueue(db, item, timestamp)


def _completed_chat_files(db, name: str, home: Path, now: int) -> None:
    """Read only new Bot Chat completion metadata. Never copy message bodies into the shared inbox."""
    path = home / 'state.db'
    if not path.is_file() or path.is_symlink():
        return
    offset = db.execute('SELECT last_id FROM chat_cursor WHERE profile=?', (name,)).fetchone()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0.2)) as source:
        latest = source.execute('SELECT coalesce(max(id),0) FROM messages').fetchone()[0]
        if offset and latest == offset[0]:
            return
        if offset and latest > offset[0]:
            rows = source.execute("""
                SELECT m.message_uid, m.timestamp FROM messages m JOIN sessions s ON m.session_id=s.id
                WHERE m.id>? AND m.id<=? AND m.timestamp>=? AND s.title='Bot Chat' AND s.source='local'
                  AND coalesce(s.last_read_at,0)<m.timestamp AND m.role='assistant' AND m.active=1
                  AND m.finish_reason='stop' AND m.tool_calls IS NULL AND m.display_kind IS NULL
                  AND m.message_uid IS NOT NULL AND instr(char(10)||m.content, char(10)||'MEDIA:')>0
                  AND m.timestamp - (SELECT u.timestamp FROM messages u WHERE u.session_id=m.session_id
                       AND u.role='user' AND u.id<m.id AND u.active=1 AND u.display_kind IS NULL
                       ORDER BY u.id DESC LIMIT 1) >= 30
                """, (offset[0], latest, now - 3600))
            for uid, timestamp in rows:
                add(db, name, 'file:' + uid, '文件已准备好', '返回这位助理的对话，点文件卡查看或下载。', int(timestamp))
        db.execute('INSERT OR REPLACE INTO chat_cursor VALUES (?,?)', (name, latest))


def scan(root: Path, now: int):
    # A receipt may be rewritten from claimed to settled. Only consume terminal, non-silent
    # cron replies. Slow, completed Bot Chat files have a separate content-free signal.
    with database(root) as db:
        track_files = (root / 'personal-data' / 'assistant-v1').is_file()
        if track_files:
            db.execute('CREATE TABLE IF NOT EXISTS chat_cursor (profile TEXT PRIMARY KEY,last_id INTEGER)')
        for name, home in profiles(root).items():
            if track_files:
                try:
                    _completed_chat_files(db, name, home, now)
                except sqlite3.Error:
                    logging.warning('Chat completion status unavailable for %s', name)
            folder = home / 'runtime' / DELIVERY_DIR_NAME
            if not folder.is_dir() or folder.resolve() != folder:
                continue
            seen = {r[0] for r in db.execute('SELECT receipt FROM seen WHERE profile=?', (name,))}
            pending = []
            for path in folder.glob('*.json'):
                if path.stem in seen or path.is_symlink():
                    continue
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
                if stat.st_size <= 4_000_000 and stat.st_mtime >= now - 30*86400:
                    pending.append((int(stat.st_mtime), path))
            for stamp, path in sorted(pending):
                ingest(db, name, path, stamp, now)
        db.execute('DELETE FROM items WHERE created_at<? AND read=1', (now-90*86400,))


def ingest(db, name, path, stamp, now):
    try:
        row = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        logging.warning('Unreadable delivery receipt for %s', name)
        return
    if (not isinstance(row, dict) or row.get('status') != 'settled' or row.get('author')
            or row.get('delivery_id') != path.stem or row.get('notification_category', 'result') != 'result'):
        return
    job = re.match(r'^\[Cronjob "([^"\n]+)" output', str(row.get('message')))
    reply = row.get('reply')
    if job and isinstance(reply, str) and reply.strip().upper() not in ('', '[SILENT]', 'NO_REPLY', '[NO_REPLY]'):
        add(db, name, path.stem, job[1], reply, stamp, historical=stamp < now-86400)


def unread_count(db, now):
    return db.execute('SELECT COUNT(*) FROM items WHERE read=0 AND coalesce(snoozed_until,0)<=?', (now,)).fetchone()[0]


def snapshot(root: Path):
    now = int(time.time())
    with database(root) as db:
        db.execute('BEGIN')
        items = [dict(row) | {'read': bool(row['read'])} for row in db.execute('''
            SELECT id,profile,title,body,priority,created_at,count,read,snoozed_until FROM items
            ORDER BY read,coalesce(snoozed_until,0)>?,max(created_at,coalesce(snoozed_until,0)) DESC LIMIT 200''', (now,))]
        unread = unread_count(db, now)
        return dict(items=items, unread=unread, quiet=quiet(db), profiles=list(profiles(root)))


def mark_read(db, item):
    if item == '*':
        db.execute('UPDATE items SET read=1 WHERE coalesce(snoozed_until,0)<=?', (int(time.time()),))
    elif not db.execute('UPDATE items SET read=1,snoozed_until=NULL WHERE id=?', (item,)).rowcount:
        return False
    db.execute('DELETE FROM outbox WHERE item IN (SELECT id FROM items WHERE read=1)')
    return True


def snooze(db, item, until):
    if not db.execute('UPDATE items SET read=0,snoozed_until=? WHERE id=?', (until, item)).rowcount:
        return False
    enqueue(db, item, until)
    return True
