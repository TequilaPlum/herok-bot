"""VAPID subscriptions and durable per-device retries. Endpoint capabilities stay local."""
import base64
import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import inbox


def allowed_endpoint(endpoint):
    try:
        url = urlsplit(endpoint)
        host = url.hostname
    except ValueError:
        return False
    if (not host or url.scheme != 'https' or host != url.netloc or not url.path.startswith('/')
            or url.fragment or not re.fullmatch(r'[!-~]{1,4096}', endpoint) or '\\' in endpoint):
        return False
    # Never make the authenticated sender an arbitrary URL fetcher.
    return (host in {'fcm.googleapis.com', 'updates.push.services.mozilla.com', 'web.push.apple.com',
                     'push.services.mozilla.com', 'push.apple.com', 'notify.windows.com'}
            or bool(re.fullmatch(r'[a-z0-9.-]+\.(?:notify\.windows\.com|push\.apple\.com)', host)))


def validate_keys(p256dh, auth):
    from cryptography.hazmat.primitives.asymmetric import ec
    if not re.fullmatch(r'[A-Za-z0-9_-]{87}', p256dh) or not re.fullmatch(r'[A-Za-z0-9_-]{22}', auth):
        raise ValueError('Malformed key')
    point = base64.urlsafe_b64decode(p256dh+'=')
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)


def public_key(root):
    return (root / 'personal-data' / 'vapid.pub').read_text().strip()


def _vapid_subject(root, vapid_data):
    for candidate in (vapid_data.get('subject'), os.environ.get('HERMES_VAPID_SUBJECT')):
        if isinstance(candidate, str) and candidate.startswith(('https://', 'mailto:')):
            return candidate
    cfg_path = root / 'config.yaml'
    if cfg_path.is_file():
        try:
            import yaml
            cfg = yaml.safe_load(cfg_path.read_text(encoding='utf-8')) or {}
            public_url = (cfg.get('webapp') or {}).get('public_url')
            if isinstance(public_url, str) and public_url.startswith('https://'):
                return public_url
        except Exception:
            pass
    return 'mailto:notifications@example.com'


def send(root, endpoint, keys, item, priority, *, test=False, verify=False):
    if not allowed_endpoint(endpoint):
        return 400
    directory = root / 'personal-data'
    vapid_data = json.loads((directory / 'vapid.json').read_text())
    payload = dict(subscription=dict(endpoint=endpoint,keys=keys), id=item, priority=priority, test=test,
                   subject=_vapid_subject(root, vapid_data), keys=vapid_data)
    # The personal deployment pins a dedicated Node runtime; never search the agent's cwd.
    node = (directory / 'node').resolve(strict=True)
    script = Path(__file__).with_name('sender.cjs')
    try:
        result = subprocess.run([str(node),str(script),'verify' if verify else 'send'], env={},
                                input=json.dumps(payload), capture_output=True, text=True, timeout=15, check=True)
        return int(result.stdout.strip())
    except (subprocess.SubprocessError, ValueError, OSError):
        logging.warning('Web Push sender unavailable')
        return 0


def dispatch(root, now):
    with inbox.database(root) as db:
        if inbox.muted(inbox.quiet(db), now):
            return
        rows = db.execute('''SELECT o.*,i.priority,d.keys FROM outbox o
            JOIN items i ON i.id=o.item JOIN devices d ON d.endpoint=o.endpoint
            WHERE o.due<=? AND i.read=0 ORDER BY o.due LIMIT 20''', (now,)).fetchall()
    for row in rows:
        item, endpoint, due = row['item'], row['endpoint'], row['due']
        match = (item, endpoint, due)
        # Do not hold a writer lock across a network request. A concurrent snooze owns its new due time.
        with inbox.database(root) as db:
            if not db.execute('SELECT 1 FROM outbox WHERE item=? AND endpoint=? AND due=?', match).fetchone():
                continue
        status = send(root, endpoint, json.loads(row['keys']), item, row['priority'])
        with inbox.database(root) as db:
            if status in (404,410):
                db.execute('DELETE FROM devices WHERE endpoint=? AND keys=?', (endpoint,row['keys']))
            elif 200 <= status < 300 or status == 400 or row['attempts'] >= 5:
                db.execute('DELETE FROM outbox WHERE item=? AND endpoint=? AND due=?', match)
            else:
                db.execute('''UPDATE outbox SET attempts=attempts+1,due=?
                    WHERE item=? AND endpoint=? AND due=?''', (now+30*4**row['attempts'], *match))
            if not 200 <= status < 300:
                logging.warning('Web Push result %d (attempt %d)', status, row['attempts']+1)


def run():
    from hermes_constants import get_hermes_home
    root = get_hermes_home().resolve()
    while (root / 'personal-data' / 'enabled').is_file():
        now = int(time.time())
        inbox.scan(root, now)
        dispatch(root, now)
        time.sleep(15)


if __name__ == '__main__':
    run()
