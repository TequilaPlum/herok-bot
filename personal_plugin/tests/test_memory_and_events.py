import json
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from hermes_sdk import turn
from hermes_sdk.testing import FakeServices, TestHost

from personal_plugin import plugin
from personal_plugin.memory.event_bus import EventBus
from personal_plugin.memory.private_memory import PrivateMemory
from personal_plugin.memory.shared_core import SharedCore
from personal_plugin.redact import contains_hard_secret, redact_text
from personal_plugin.storage import private_root, shared_root
from personal_plugin.tests.rig import listening, rig_home
from scripts.desktop_rig.procs import allocate_ports

NOW = datetime(2026, 12, 31, tzinfo=UTC)
TURN = dict(session_id="chat", user_message="继续", conversation_history=[], is_first_turn=True)


def test_scoped_core_crud_and_window(tmp_path):
    home = tmp_path / "profiles" / "coach"
    assert shared_root(home) == shared_root(tmp_path) == tmp_path / "personal-data"
    assert private_root(home) == home / "personal-data"
    store = SharedCore(shared_root(home))
    fact = store.save_fact("preference", "Language", "English", allowed_bots=["coach"])
    assert store.facts("coach") == [fact] and store.facts("other") == []
    store.save_fact("preference", "Language", "Chinese", id=fact["id"])
    assert store.facts("other")[0]["content"] == "Chinese"
    event = store.save_event("Interview", "phone", NOW + timedelta(days=3))
    assert not store.upcoming(NOW, 48)
    store.save_event("Interview", "onsite", "2027-01-01T08:00:00+08:00", id=event["id"])
    assert store.upcoming(NOW, 48)[0]["summary"] == "onsite"
    store.revoke("facts", fact["id"])
    store.revoke("events", event["id"])
    assert not store.events() and not store.facts()
    assert store.events(True)[0]["revoked_at"]
    with pytest.raises(LookupError):
        store.save_fact("goal", "Language", "undo", id=fact["id"])


def test_focus_and_preferences_do_not_cross_profiles(tmp_path):
    other = PrivateMemory(tmp_path / "profiles" / "coach")
    own = PrivateMemory(tmp_path)
    own.set_focus("one", "积分", evidence="attempted", step_hold=True)
    assert own.interrupt("one", "日期")["status"] == "interrupted"
    assert not other.focus("one") and not own.focus("two")
    resumed = own.resume("one")
    assert resumed["task"] == "积分" and resumed["step_hold"] and resumed["evidence"] == "attempted"
    assert resumed["status"] == "active" and not resumed["side_topic"]
    own.set_style("style", "直说", "global")
    own.set_style("style", "多举例")
    assert own.styles()[0]["instruction"] == "多举例"
    assert other.styles()[0]["instruction"] == "直说"
    other.revoke_style("style", "global")
    assert other.styles() == [] and len(own.styles()) == 1


def test_supersede_rollback_tombstones_and_retention(tmp_path):
    store = PrivateMemory(tmp_path)
    old = store.remember("language", "English")
    new = store.remember("language", "Chinese")
    assert store.memories(history=True)[1]["status"] == "superseded"
    store.remember("exam", "Study", tier="P2", expires_at=NOW + timedelta(hours=1))
    assert len(store.memories(NOW)) == 2 and store.memories(NOW + timedelta(hours=1)) == [new]
    store.rollback(old["version"])
    assert store.memories() == [old]
    store.forget(old["id"])
    store.rollback(old["version"])
    assert not store.memories()
    with pytest.raises(ValueError, match="forgotten"):
        store.remember("different", "  ENGLISH ")
    for index in range(34):
        store.remember("number", str(index))
    assert len(store.versions()) == 32
    with pytest.raises(LookupError):
        store.rollback(old["version"])


@pytest.mark.parametrize(
    "secret",
    [
        "sk-proj-abcdef12345",
        "Bearer abcdefghijkl",
        "Basic YTpi",
        "eyJabc.abc.def",
        "password='blue red'",
        "https://user:hunter@host",
        "https://host?token=abcdef",
        "-----BEGIN RSA PRIVATE KEY-----\nprivate\n-----END RSA PRIVATE KEY-----",
        "/home/user/.env.local",
        "~/.ssh/id_rsa",
        '{"api_key":"abcdef"}',
    ],
)
def test_redaction(secret):
    assert contains_hard_secret(secret)
    clean = redact_text(f"before {secret} after")
    assert "[REDACTED]" in clean and secret not in clean and not contains_hard_secret(clean)
    assert clean == redact_text(clean)


def test_share_once_per_target_and_revoke(tmp_path):
    bus = EventBus(shared_root(tmp_path))
    with TestHost(plugin, services=FakeServices(profile_home=tmp_path)) as source:
        payload = dict(topic="面试", summary="改到周五 token=abcdef", target_bots_or_tags=["coach", "#mail"])
        first = source.call_tool("share_to_team", payload)
        second = source.call_tool("share_to_team", payload)
        assert isinstance(second, dict) and second["duplicate"]
        assert isinstance(first, dict) and "abcdef" not in str(bus.feed())
        with pytest.raises(ValueError, match="secrets"):
            source.call_tool("share_to_team", {**payload, "summary": "Bearer abcdefghijkl"})
    assert not bus.query_unread_for_bot("other")
    with TestHost(plugin, services=FakeServices(profile_home=tmp_path / "profiles" / "coach")) as coach:
        output = coach.fire_hook(turn.before_start, TURN)[0]
        assert isinstance(output, dict) and "改到周五" in output["context"]
        assert coach.fire_hook(turn.before_start, TURN) == [None]
    assert bus.query_unread_for_bot("other", ["mail"])
    bus.revoke_event(first["id"])
    assert not bus.query_unread_for_bot("other", ["mail"])
    assert bus.feed()[0]["revoked_at"]


def test_ttl_concurrent_dedup_and_consumption(tmp_path):
    bus = EventBus(shared_root(tmp_path))
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(lambda _: bus.publish_event("mail", "exam", "Friday", ["*"], now=NOW), range(6))
        )
        assert sum(not item["duplicate"] for item in results) == 1
        receipts = list(
            pool.map(lambda _: bus.query_unread_for_bot("coach", now=NOW, consume=True), range(6))
        )
    assert sum(map(len, receipts)) == 1
    assert not bus.query_unread_for_bot("second", now=NOW + timedelta(days=7))
    assert not bus.publish_event("mail", "exam", "Friday", ["*"], now=NOW + timedelta(days=7))["duplicate"]


def test_real_agent_preserves_wire_prefix(tmp_path, monkeypatch):
    (port,) = allocate_ports(1, set())
    home, base = rig_home(tmp_path, port)
    monkeypatch.setenv("HERMES_HOME", str(home))
    from hermes_cli.plugins import discover_plugins
    from run_agent import AIAgent

    discover_plugins()
    requests = []
    send = httpx.Client.send

    def capture(client, request, **kwargs):
        if str(request.url) == base + "/chat/completions":
            requests.append(json.loads(request.read())["messages"])
        return send(client, request, **kwargs)

    monkeypatch.setattr(httpx.Client, "send", capture)
    bus = EventBus(shared_root(home))
    with listening(
        ["scripts/desktop_rig/fake_provider.py", str(port), str(tmp_path / "log")], port, os.environ.copy()
    ):
        agent = AIAgent(
            api_key="fake",
            provider="custom",
            base_url=base,
            model="fake-model",
            enabled_toolsets=["file"],
            quiet_mode=True,
            skip_context_files=True,
            skip_memory=True,
        )
        try:
            bus.publish_event("peer", "Alpha", "first-marker", ["default"])
            first = agent.run_conversation("first question")
            bus.publish_event("peer", "Beta", "second-marker", ["default"])
            agent.run_conversation("second question", conversation_history=first["messages"])
        finally:
            agent.close()
    a, b = [req for req in requests if "question" in str(req[-1])]
    assert a[0]["role"] == "system" and a[0] == b[0]
    assert b[: len(a)] == a and "first-marker" in str(a[-1])
    assert "second-marker" in str(b[-1]) and "first-marker" not in str(b[-1])


def test_urgent_share_posts_once_and_background_turn_cannot_claim(tmp_path):
    from hermes_sdk.testing import FakeSession

    services = FakeServices(profile_home=tmp_path)
    payload = dict(
        topic="面试", summary="紧急改期 token=secret", target_bots_or_tags="coach", importance="urgent"
    )
    with TestHost(plugin, services=services) as source:
        receipt = source.call_tool("share_to_team", payload)
        assert isinstance(receipt, dict)
        assert receipt["route"] == "urgent" and receipt["chat_posted"]
        second = source.call_tool("share_to_team", payload)
        assert isinstance(second, dict) and second["duplicate"]
        assert len(services.session.posts) == 1 and "secret" not in str(services.session.posts)
    home = tmp_path / "profiles" / "coach"
    background = FakeServices(profile_home=home, session=FakeSession(fork_origin="background_review"))
    with TestHost(plugin, services=background) as host:
        assert host.fire_hook(turn.before_start, TURN) == [None]
    assert EventBus(shared_root(home)).query_unread_for_bot("coach")


def test_turn_after_compression_reads_root_focus_and_keeps_overflow_unread(tmp_path):
    sessions = Mock()
    sessions.lineage.return_value = ("original", "chat")

    store = PrivateMemory(tmp_path)
    store.set_focus("original", "integrals", step_hold=True)
    store.remember("topic", "geometry")
    store.set_style("language", "Chinese")
    bus = EventBus(shared_root(tmp_path))
    core = SharedCore(shared_root(tmp_path))
    core.save_fact("preference", "subject", "mathematics")
    core.save_fact("goal", "private", "forbidden", allowed_bots=["other"])
    core.save_event("exam", "morning", datetime.now(UTC) + timedelta(hours=24))
    for index in range(5):
        bus.publish_event("peer", f"part{index}", "A" * 1200, ["*"])
    with TestHost(plugin, services=FakeServices(profile_home=tmp_path, sessions=sessions)) as host:
        output = host.fire_hook(turn.before_start, TURN)[0]
        assert isinstance(output, dict)
        context = output["context"]
        assert len(context) <= 4096 and "forbidden" not in context
        assert all(word in context for word in ("integrals", "geometry", "Chinese", "exam", "mathematics"))
        assert len(bus.query_unread_for_bot("default")) == 2
