"""Authenticated endpoints for an explicitly provisioned single-owner Webapp."""
import json
import time
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from hermes_cli.web_server_surface import surface
from . import inbox, records, push


def owner(request: Request, response: Response) -> Path:
    # Only the local username/password owner. Never a service token, relay or SSO user.
    state = request.app.state
    session = getattr(request.state, 'session', None)
    if (surface(state) != 'webapp' or not getattr(state, 'auth_required', False)
            or getattr(session, 'provider', None) != 'basic'):
        raise HTTPException(403)
    if not getattr(state, 'webapp_home', None):
        raise HTTPException(404)
    root = Path(state.webapp_home).resolve()
    if not (root / 'personal-data' / 'enabled').is_file():
        raise HTTPException(404)
    response.headers['Cache-Control'] = 'no-store'
    return root


Root = Annotated[Path, Depends(owner)]
router = APIRouter(prefix='/api/personal')


class Body(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Item(Body):
    id: str


class Snooze(Item):
    until: int


Clock = Annotated[str, Field(pattern=r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$')]


class Quiet(Body):
    enabled: bool
    start: Clock
    end: Clock


@router.get('/badge')
def badge(root: Root):
    with inbox.database(root) as db:
        return {'unread': inbox.unread_count(db, int(time.time()))}


@router.get('')
def overview(root: Root):
    return {**inbox.snapshot(root), 'public_key': push.public_key(root)}


@router.post('/quiet')
def quiet(root: Root, data: Quiet):
    if data.enabled and data.start == data.end:
        raise HTTPException(422, '请选择不同的开始和结束时间')
    with inbox.database(root) as db:
        db.execute('UPDATE settings SET enabled=?,start=?,end=?', (data.enabled, data.start, data.end))
    return {'ok': True}


@router.post('/read')
def read(root: Root, data: Item):
    with inbox.database(root) as db:
        if not inbox.mark_read(db, data.id):
            raise HTTPException(404)
    return {'ok': True}


@router.post('/snooze')
def remind_later(root: Root, data: Snooze):
    now = time.time()
    if not now < data.until <= now + 31 * 86400:
        raise HTTPException(422, '提醒时间应在未来 31 天内')
    with inbox.database(root) as db:
        if not inbox.snooze(db, data.id, data.until):
            raise HTTPException(404)
    return {'ok': True}


class Device(Body):
    endpoint: str = Field(max_length=4096)


class Keys(Body):
    p256dh: str
    auth: str


class Subscription(Device):
    keys: Keys


@router.post('/subscribe')
def subscribe(root: Root, data: Subscription):
    if not push.allowed_endpoint(data.endpoint):
        raise HTTPException(422, '不支持此推送服务')
    try:
        push.validate_keys(data.keys.p256dh, data.keys.auth)
    except ValueError as exc:
        raise HTTPException(422, '无效的订阅密钥') from exc
    with inbox.database(root) as db:
        db.execute('''INSERT INTO devices VALUES(?,?) ON CONFLICT(endpoint)
                      DO UPDATE SET keys=excluded.keys''', (data.endpoint, data.keys.model_dump_json()))
    return {'ok': True}


@router.post('/subscribed')
def subscribed(root: Root, data: Device):
    with inbox.database(root) as db:
        row = db.execute('SELECT 1 FROM devices WHERE endpoint=?', (data.endpoint,)).fetchone()
        return {'subscribed': bool(row)}


@router.post('/unsubscribe')
def unsubscribe(root: Root, data: Device):
    with inbox.database(root) as db:
        db.execute('DELETE FROM devices WHERE endpoint=?', (data.endpoint,))
    return {'ok': True}


@router.post('/test')
def test_delivery(root: Root, data: Device):
    with inbox.database(root) as db:
        device = db.execute('SELECT keys FROM devices WHERE endpoint=?', (data.endpoint,)).fetchone()
    if not device:
        raise HTTPException(404, '请先开启推送')
    status = push.send(root, data.endpoint, json.loads(device['keys']), uuid.uuid4().hex, 'normal', test=True)
    if status in (404, 410):
        unsubscribe(root, data)
        raise HTTPException(410, '订阅已失效，请重新开启')
    if not 200 <= status < 300:
        raise HTTPException(502, '推送服务暂时不可用')
    return {'ok': True}


class Location(Body):
    profile: str
    shared: bool


class Record(Location):
    kind: str
    title: str
    body: str
    fields: dict
    id: str | None = None


class Delete(Location):
    id: str


def profile_home(root: Path, name: str) -> Path:
    path = inbox.profiles(root).get(name)
    if path is None:
        raise HTTPException(404, '找不到助手')
    return path


@router.get('/records')
def read_records(root: Root, profile: str, shared: bool = False, q: str = ''):
    try:
        return {'records': records.list_records(profile_home(root, profile), shared, q)}
    except ValueError as exc:
        raise HTTPException(422, '无效的查询') from exc


@router.post('/records')
def save_record(root: Root, data: Record):
    try:
        records.put_record(profile_home(root, data.profile), data.shared, kind=data.kind,
                           title=data.title, body=data.body, fields=data.fields, record_id=data.id)
    except ValueError as exc:
        raise HTTPException(422, '请检查记录内容和所属范围') from exc
    return {'ok': True}


@router.post('/delete-record')
def remove(root: Root, data: Delete):
    try:
        deleted = records.delete_record(profile_home(root, data.profile), data.shared, data.id)
    except ValueError as exc:
        raise HTTPException(422, '无效的记录') from exc
    if not deleted:
        raise HTTPException(404)
    return {'ok': True}
