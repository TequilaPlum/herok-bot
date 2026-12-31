import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from personal_plugin.handoff.store import Handoffs
from personal_plugin.install_dev import install_dev
from personal_plugin.memory.event_bus import EventBus
from personal_plugin.memory.private_memory import PrivateMemory
from personal_plugin.memory.shared_core import SharedCore
from personal_plugin.proactive import push
from personal_plugin.proactive.health import health_lamps
from personal_plugin.proactive.inbox import Center
from personal_plugin.proactive.router import evaluate_signal
from personal_plugin.proactive.suggestions import get_next_suggestions
from personal_plugin.storage import shared_root

NOW = datetime(2026, 12, 30, 23, tzinfo=UTC)
SIGNAL = dict(source="mail", bot="coach", title="Update", body="Invitation", tags=["career"])


def subscription():
    client = ec.generate_private_key(ec.SECP256R1())
    point = client.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return {
        "endpoint": "https://fcm.googleapis.com/test",
        "keys": {
            "auth": base64.urlsafe_b64encode(b"a" * 16).decode(),
            "p256dh": base64.urlsafe_b64encode(point).decode(),
        },
    }


def test_routing_and_audit(tmp_path):
    root = shared_root(tmp_path)
    center = Center(root)
    center.configure(timezone="UTC")

    def route(minutes=0, **updates):
        return evaluate_signal(root, {**SIGNAL, **updates}, now=NOW + timedelta(minutes=minutes))

    assert route(body="No changes").route == "suppressed"
    assert route().route == "inbox"
    assert route(29).reason == "duplicate"
    assert route(30).route == "inbox"
    center.configure(muted_topics=["career"])
    assert route(31).reason == "muted"
    assert route(is_error=True).route == "urgent"
    assert route(severity="urgent").bypass_quiet_hours
    assert len(center.items()) == 4
    with center.connect() as db:
        assert [r[0] for r in db.execute("SELECT reason FROM audit")] == ["unchanged", "duplicate", "muted"]
    core = SharedCore(root)
    event = core.save_event("Interview", "final", NOW + timedelta(hours=48), tags=["career"])
    assert route().matched_event_ids == [event["id"]] and route().reason == "imminent_event"
    core.revoke("events", event["id"])
    assert route().route == "suppressed"
    center.configure(muted_topics=[])
    bus = EventBus(root)
    team = bus.publish_event("peer", "Invitation", "New date", ["coach"], importance="high", now=NOW)
    assert team["route"] == "inbox"
    assert route(60).reason == "related_team_event"
    bus.revoke_event(team["id"])
    assert route(90).reason == "update"


def test_snooze_quiet_hours_and_immediate_push(tmp_path):
    root = shared_root(tmp_path)
    push.subscribe(root, **subscription())
    center = Center(root)
    center.configure(start_hour=22, end_hour=7, timezone="UTC", snooze_until=NOW + timedelta(hours=12))
    sent = []

    def sender(subscription, payload, vapid):
        sent.append(payload)
        return 201

    for delta, expected in [(0, "silent"), (10, "silent"), (12, "delivered")]:
        assert (
            evaluate_signal(root, SIGNAL, now=NOW + timedelta(hours=delta), sender=sender).push_status
            == expected
        )
    assert len(sent) == 1
    urgent = evaluate_signal(root, {**SIGNAL, "is_error": True}, now=NOW, sender=sender)
    assert urgent.bypass_quiet_hours and len(sent) == 2
    center.configure(snooze_until=None)
    assert evaluate_signal(root, {**SIGNAL, "body": "quiet"}, now=NOW, sender=sender).push_status == "silent"


def test_push_validation_delivery_and_health(tmp_path, monkeypatch):
    root = shared_root(tmp_path)
    assert push.send_test_push(root)["status"] == "no_subscriptions"
    lights = health_lamps(tmp_path)
    assert set(lights) == {"cron", "inbox", "push", "review", "studio", "event_bus", "connectors", "distiller"}
    assert lights["distiller"]["status"] == "warn"
    assert lights["push"]["status"] == "warn"
    data = subscription()
    with pytest.raises(ValueError):
        push.subscribe(root, data["endpoint"], {"auth": "invalid"})
    with pytest.raises(ValueError):
        push.subscribe(root, "http://localhost", data["keys"])
    info = push.subscribe(root, **data)
    assert info["subscriptions"] == 1 and info == push.subscribe(root, **data)
    assert (root / "vapid.json").stat().st_mode & 0o777 == 0o600
    assert health_lamps(tmp_path)["push"]["status"] == "ok"
    packets = []

    def capture(url, **kwargs):
        packets.append(kwargs)
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(push.httpx, "post", capture)
    assert push.send_test_push(root)["status"] == "delivered"
    assert len(packets) == 1 and packets[0]["headers"]["Authorization"].startswith("vapid t=")
    assert packets[0]["headers"]["Content-Encoding"] == "aes128gcm"
    assert packets[0]["content"][20] == 65 and "测试".encode() not in packets[0]["content"]
    assert push.send_test_push(root, sender=lambda *_: 410)["status"] == "error"
    assert push.push_status(root)["subscriptions"] == 0


def test_next_suggestions_are_non_consuming(tmp_path):
    peer = tmp_path / "profiles" / "peer"
    peer.mkdir(parents=True)
    private = PrivateMemory(peer)
    private.set_focus("chat", "Study")
    private.interrupt("chat", "Break")
    bus = EventBus(shared_root(tmp_path))
    event = bus.publish_event("mail", "Exam", "Tomorrow", ["peer"])
    tasks = Handoffs(peer)
    job = tasks.create(
        "dispatch_task", "default", "Read", runner=lambda _: {"status": "completed", "result_summary": "Done"}
    )
    Handoffs(tmp_path).create("queue_todo", "peer", "Follow up")

    def suggestions():
        return [r["source"] for r in get_next_suggestions(tmp_path, "peer", "chat", "MEDIA:/tmp/p.pdf")]

    assert suggestions() == suggestions() == ["focus", "team_event", "handoff"]
    private.resume("chat")
    bus.revoke_event(event["id"])
    tasks.bring_back(job["id"])
    assert suggestions() == ["media", "todo"]


def test_real_cron_delivery_dispositions(tmp_path, monkeypatch):
    home = install_dev(tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home))
    from bots import live_delivery
    from cron.scheduler_delivery import _deliver_to_bot_chat
    from hermes_cli.plugins import discover_plugins, get_plugin_manager

    discover_plugins()
    sent = []
    monkeypatch.setattr(live_delivery, "find_canonical_live_owner", lambda home: {"session_id": "test"})

    def settle(home, owner, message, *, delivery_id, presentation, **kwargs):
        sent.append(message)
        return {"status": "settled", "message": message, **kwargs}

    monkeypatch.setattr(live_delivery, "deliver_to_live_owner", settle)

    def deliver(key, content, failure=False):
        job: dict = dict(id="news", name="Update", execution_id=key)
        assert _deliver_to_bot_chat(job, content, "", for_failure=failure) is None
        return job["_bot_chat_delivery_receipts"]["bot-chat:(own)"]["status"]

    assert deliver("1", "New article") == deliver("1", "New article") == "inbox"
    assert deliver("2", "New article") == "suppressed"
    assert not sent and len(Center(shared_root(home)).items()) == 1
    assert deliver("3", "Urgent: alert") == "settled"
    assert deliver("4", "Failure", True) == "settled"
    assert len(sent) == 2
    registry = get_plugin_manager()._plugin_rpc_methods
    method = "plugin.hermes-personal.cron.before_delivery"

    def fail(_):
        raise RuntimeError("offline")

    monkeypatch.setitem(registry, method, fail)
    assert deliver("5", "Normal") == "settled"
    monkeypatch.delitem(registry, method)
    assert deliver("6", "Normal") == "settled" and len(sent) == 4
