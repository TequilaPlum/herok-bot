import json
import sqlite3
from contextlib import closing
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import inbox


class Inbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / 'profiles' / 'study-assistant'
        self.home.mkdir(parents=True)
        (self.home / 'profile.yaml').touch()
        self.box = self.home / 'runtime' / inbox.DELIVERY_DIR_NAME
        self.box.mkdir(parents=True)
        self.now = int(time.time())

    def emit(self, key, **changes):
        data = dict(delivery_id=key, message='[Cronjob "canvas-daily-ddl" output — details]', reply='提醒', status='settled')
        (self.box / (key+'.json')).write_text(json.dumps(data | changes))

    def test_settlement_and_dedupe(self):
        self.emit('one', status='claimed')
        self.emit('two', reply='[SILENT]')
        self.emit('three', author='agent')
        self.emit('four', message='private')
        inbox.scan(self.root, self.now)
        self.assertEqual(inbox.snapshot(self.root)['unread'], 0)
        self.emit('one')
        self.emit('five')
        for _ in range(2):
            inbox.scan(self.root, self.now)
        item, = inbox.snapshot(self.root)['items']
        self.assertEqual((item['priority'],item['count'],item['profile']), ('high',2,'study-assistant'))

    def test_one_notification_per_device_and_read_cancellation(self):
        with inbox.database(self.root) as db:
            db.execute("INSERT INTO devices VALUES('phone','{}')")
        self.emit('one')
        inbox.scan(self.root,self.now)
        item = inbox.snapshot(self.root)['items'][0]['id']
        with inbox.database(self.root) as db:
            inbox.snooze(db,item,self.now+100)
            inbox.mark_read(db,'*')
            self.assertEqual([tuple(r) for r in db.execute('SELECT item,due FROM outbox')],[(item,self.now+100)])
        self.assertEqual(inbox.snapshot(self.root)['unread'],0)
        with inbox.database(self.root) as db:
            inbox.mark_read(db,item)
            self.assertIsNone(db.execute('SELECT * FROM outbox').fetchone())

    def test_file_completion_after_subscription_no_backfill_or_content(self):
        with inbox.database(self.root) as db:
            db.execute("INSERT INTO devices VALUES('phone','{}')")
        (self.root / 'personal-data/assistant-v1').touch()
        with closing(sqlite3.connect(self.home / 'state.db')) as src:
            src.executescript("""
                CREATE TABLE sessions (id,title,source,last_read_at);
                INSERT INTO sessions VALUES (1,'Bot Chat','local',NULL);
                CREATE TABLE messages(id INTEGER PRIMARY KEY,session_id,role,timestamp,active,display_kind,
                                      message_uid,content,finish_reason,tool_calls);
                """)
            def reply(uid, seconds):
                with src:
                    src.execute("INSERT INTO messages VALUES(NULL,1,'user',?,1,NULL,'ask','private',NULL,NULL)",
                                (self.now-seconds,))
                    src.execute("INSERT INTO messages VALUES(NULL,1,'assistant',?,1,NULL,?,?,'stop',NULL)",
                                (self.now,uid,'private answer\nMEDIA:/private/secret.md'))
            reply('old', 60)
            inbox.scan(self.root, self.now)
            reply('instant', 5)
            reply('ready', 60)
            inbox.scan(self.root, self.now)
            inbox.scan(self.root, self.now)
        item, = inbox.snapshot(self.root)['items']
        self.assertEqual((item['title'], item['count']), ('文件已准备好', 1))
        self.assertNotIn('private', item['body'])
        with inbox.database(self.root) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outbox').fetchone()[0], 1)

    def test_quiet_midnight_and_boundaries(self):
        with inbox.database(self.root) as db:
            prefs = inbox.quiet(db) | {'enabled':True}
        for h in (0,7,8,21,22,23):
            now = datetime(2026,12,10,h,tzinfo=ZoneInfo('Asia/Hong_Kong')).timestamp()
            self.assertEqual(inbox.muted(prefs,now), h>=22 or h<8)
