"""Hermes runtime contract (no network or user home); uses a real Web Push encrypted request."""
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from . import inbox, push, routes


class TestPersonal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name).resolve()
        folder = root / 'personal-data'
        folder.mkdir(mode=0o700)
        (folder / 'enabled').touch()
        (folder / 'node').symlink_to(shutil.which('node'))
        sender = Path(__file__).with_name('sender.cjs')
        keys = subprocess.check_output(['node',str(sender),'generate'],text=True)
        (folder / 'vapid.json').write_text(keys)
        (folder / 'vapid.pub').write_text(json.loads(keys)['publicKey'])
        app = FastAPI()
        app.state.webapp_home = root
        app.state.ui_surface = 'webapp'
        app.state.auth_required = True
        self.provider = 'basic'

        @app.middleware('http')
        async def auth(request: Request, call_next):
            request.state.session = SimpleNamespace(provider=self.provider)
            return await call_next(request)

        app.include_router(routes.router)
        self.client = TestClient(app, base_url='https://testserver/api/personal/')
        self.device = {'endpoint':'https://web.push.apple.com/abc'}
        self.keys = {'p256dh':push.public_key(root),'auth':base64.urlsafe_b64encode(os.urandom(16)).decode().strip('=')}

    def test_owner(self):
        self.assertEqual(self.client.get('https://testserver/api/personal').status_code,200)
        for provider in ('token',None,'other'):
            self.provider = provider
            self.assertEqual(self.client.get('records?profile=default').status_code,403)
        self.provider = 'basic'
        self.assertEqual(self.client.get('records?profile=..').status_code,404)
        record = dict(profile='default', shared=True,kind='test',title='中文',body='abc',fields={'n':1})
        self.assertTrue(self.client.post('records',json=record).json()['ok'])
        self.assertEqual(self.client.get('records?profile=default').json()['records'],[])
        row, = self.client.get('records?profile=default&shared=true').json()['records']
        self.assertEqual(row['fields'],{'n':1})
        self.assertTrue(self.client.post('delete-record', json=dict(profile='default',shared=True,id=row['id'])).json()['ok'])

    def test_encrypted_push_and_expiry(self):
        for endpoint in ('https://127.0.0.1/', 'https://fcm.googleapis.com@localhost/','https://web.push.apple.com.bad/', 'http://notify.windows.com/'):
            self.assertEqual(self.client.post('subscribe', json=dict(endpoint=endpoint, keys=self.keys)).status_code,422)
        self.assertTrue(self.client.post('subscribe',json=dict(**self.device,keys=self.keys)).json()['ok'])
        self.assertTrue(self.client.post('subscribed',json=self.device).json()['subscribed'])
        self.assertEqual(push.send(self.root,self.device['endpoint'],self.keys,'a'*32,'high',verify=True),204)
        now = int(time.time())
        with inbox.database(self.root) as db:
            inbox.add(db,'default','key','test','secret message',now)
        self.assertTrue(self.client.post('quiet',json=dict(enabled=True,start='00:00',end='23:59')).json()['ok'])
        with patch.object(push,'send',return_value=410) as send,patch.object(inbox,'muted',return_value=True):
            push.dispatch(self.root,now)
            send.assert_not_called()
        self.client.post('quiet',json=dict(enabled=False,start='22:00',end='08:00'))
        with patch.object(push,'send',side_effect=[503,410]) as send:
            for when in (now,now+1,now+31):
                push.dispatch(self.root,when)
            self.assertEqual(send.call_count,2)
        self.assertFalse(self.client.post('subscribed',json=self.device).json()['subscribed'])
        with inbox.database(self.root) as db:
            self.assertFalse(db.execute('SELECT * FROM outbox').fetchall())
