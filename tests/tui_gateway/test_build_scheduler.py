"""Deferred builds: concurrency, per-generation ownership and waiting prompt priority."""

from contextvars import ContextVar
import threading
from types import SimpleNamespace

import pytest

from tui_gateway import entry, server
from tui_gateway.builds import scheduler
from tui_gateway.user_messages import AGENT_BUILD_ABANDONED


@pytest.fixture
def builds(monkeypatch, tmp_path):
    calls = []
    caller = ContextVar("build-caller", default=None)
    release = threading.Event()
    entered = {}
    records = []
    monkeypatch.setattr(server, "_sessions", {})
    monkeypatch.setattr(server, "_agent_build_queue", scheduler.AgentBuildQueue(max_workers=2))
    monkeypatch.setattr(entry, "ensure_mcp_discovery_started", lambda: None)
    monkeypatch.setattr(server, "_wire_session_agent", lambda *_: False)
    monkeypatch.setattr(server, "_announce_built_agent", lambda *_: None)
    monkeypatch.setattr(server, "_config_model_target", lambda: None)
    monkeypatch.setattr(server, "_register_session_cwd", lambda *_: None)

    def make(sid, key, **kwargs):
        calls.append((sid, caller.get()))
        entered[sid].set()
        if sid.startswith("hold") and not release.wait(15):
            raise TimeoutError("test failed to release build")
        return SimpleNamespace(session_id=key)

    monkeypatch.setattr(server, "_make_agent", make)

    def start(sid, *, running=False, register=True):
        session = dict(agent=None, session_key=sid, agent_ready=threading.Event(), cwd=str(tmp_path),
                       running=running, history=[], history_lock=threading.Lock())
        entered[sid] = threading.Event()
        records.append(session)
        if register:
            server._sessions[sid] = session
        token = caller.set(sid)
        try:
            server._start_agent_build(sid, session)
        finally:
            caller.reset(token)
        return session

    yield SimpleNamespace(start=start, entered=entered, calls=calls, release=release)
    release.set()
    for session in records:
        session["_agent_build_thread"].join(timeout=10)
        assert session["agent_ready"].is_set()


def test_reused_sid_cannot_receive_a_previous_records_build(builds):
    replacement = {"session_key": "new", "agent": None}
    server._sessions["old"] = replacement
    old = builds.start("old", register=False)
    assert old["agent_ready"].wait(5)
    assert old["agent_error"] == AGENT_BUILD_ABANDONED
    assert replacement == {"session_key": "new", "agent": None}
    assert builds.calls == []


def test_queued_build_is_live_promotable_and_cancellable(builds):
    builds.start("hold-warm")
    assert builds.entered["hold-warm"].wait(5)
    warm = builds.start("warm")
    closed = builds.start("closed")
    promoted = builds.start("prompt")
    assert warm["_agent_build_thread"].is_alive()
    assert not server._session_is_lru_evictable("warm", warm)
    promoted["running"] = True
    server._start_agent_build("prompt", promoted)
    assert promoted["agent_ready"].wait(5)
    assert promoted["agent"] is not None
    assert builds.calls == [("hold-warm", "hold-warm"), ("prompt", "prompt")]

    builds.start("hold-prompt", running=True)
    assert builds.entered["hold-prompt"].wait(5)
    next_prompt = builds.start("next", running=True)
    assert server._close_session_by_id("closed")
    assert closed["agent_ready"].wait(5)
    assert closed["agent_error"] == AGENT_BUILD_ABANDONED
    assert not next_prompt["agent_ready"].is_set()
    builds.release.set()
    assert next_prompt["agent_ready"].wait(5) and warm["agent_ready"].wait(5)
    assert sorted(builds.calls) == [(sid, sid) for sid in ("hold-prompt", "hold-warm", "next", "prompt", "warm")]


def test_worker_start_failure_releases_waiters_and_allows_retry(builds, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError("cannot start build worker")

    with monkeypatch.context() as patch:
        patch.setattr(scheduler, "spawn_context_thread", unavailable)
        session = builds.start("retry", running=True)
        failed = session["agent_ready"]
        assert failed.is_set() and "cannot start build worker" in session["agent_error"]
    assert server._restart_completed_failed_agent_build("retry", session, failed)
    assert session["agent_ready"].wait(5)
    assert session["agent"] is not None
    assert builds.calls == [("retry", None)]
