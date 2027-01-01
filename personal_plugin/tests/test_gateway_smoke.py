"""Real SDK loader, Webapp HTTP and TUI WebSocket routes, and the free desktop rig provider."""

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from hermes_sdk import API_VERSION
from personal_plugin.tests.rig import listening, rig_home, seed_chat
from scripts.desktop_rig.procs import allocate_ports

HEALTH = "/api/plugins/hermes-personal/health"


def ping(url, origin, protocols=None):
    with connect(url, origin=origin, subprotocols=protocols, open_timeout=10, close_timeout=3, proxy=None) as ws:
        assert json.loads(ws.recv(timeout=15))["params"]["type"] == "gateway.ready"
        ws.send(json.dumps({"jsonrpc": "2.0", "method": "gateway.ping", "id": 1}))
        for _ in range(20):
            reply = json.loads(ws.recv(timeout=5))
            if reply.get("id") == 1:
                assert reply["result"] == {"ok": True}
                return
        pytest.fail("No gateway.ping reply")


def test_gateway_smoke(tmp_path):
    port, provider = allocate_ports(2, set())
    origin = f"http://127.0.0.1:{port}"
    socket = f"ws://127.0.0.1:{port}/api/ws"
    home, base = rig_home(tmp_path, provider)
    from tests.gateway.fixtures.storage_handles import storage_handle

    with storage_handle(home) as store:
        seed_chat(store, home)
    token, password = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    env = dict(os.environ, HERMES_HOME=str(home), HERMES_DASHBOARD_SESSION_TOKEN=token,
               HERMES_DASHBOARD_BASIC_AUTH_USERNAME="owner", HERMES_DASHBOARD_BASIC_AUTH_PASSWORD=password)
    log = tmp_path / "requests.jsonl"
    with listening(["scripts/desktop_rig/fake_provider.py", str(provider), str(log)], provider, os.environ.copy()), \
            listening(["-m", "personal_plugin.tests.serve_gateway", str(port)], port, env), \
            httpx.Client(base_url=origin, timeout=15, trust_env=False) as client:
        assert client.get(HEALTH).status_code == 401
        prefix = "/api/plugins/hermes-personal/memory/distill/"
        assert client.get(prefix + "status").status_code == 401
        assert client.post(prefix + "run").status_code == 401
        history = "/api/plugins/hermes-personal/chat/history?profile=default"
        assert client.get(history).status_code == 401
        response = client.get(HEALTH, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "ok" and body["plugin"] == "hermes-personal"
        assert body["api_version"] == API_VERSION
        assert body["health"]["review"]["status"] == "ok"
        assert set(body["subsystems"]) == {"studio", "memory", "handoff", "connectors", "proactive"}
        result = client.get(history, headers={"Authorization": f"Bearer {token}"})
        assert result.status_code == 200, result.text
        chat = result.json()
        assert chat["session_id"] == chat["root_session_id"] == "stored-chat"
        assert [row["role"] for row in chat["messages"]] == ["user", "assistant"]
        assert chat["preview"] == "是否需要介入：当前无异常告警"
        assert not log.exists() or not log.read_text()
        ping(f"{socket}?token={token}", origin)

        login = client.post("/auth/password-login", json={"provider": "basic", "username": "owner", "password": password})
        assert login.status_code == 200, login.text
        assert client.get(HEALTH).json() == body
        exercise_personal_api(client, home)
        assert client.post(prefix + "run?profile=coach", json={"force": "no"}).status_code == 422
        skipped = client.post(prefix + "run?profile=coach").raise_for_status().json()
        assert skipped["bot_slug"] == "coach" and skipped["last_status"] == "skipped", skipped
        # The loopback provider supports scripted structured replies via its steps marker.
        reply = {"shared_facts": [{"id": None, "category": "preference", "title": "语言", "content": "中文"}],
                 "key_events": [], "private_memories": [], "team_shares": []}
        (home / "memories").mkdir(exist_ok=True)
        (home / "memories/USER.md").write_text("[[steps: {extract} " + json.dumps(reply, ensure_ascii=False) + "]]")
        run = client.post(prefix + "run?profile=default", json={"force": False}).raise_for_status().json()
        assert run["last_status"] == "ok" and run["last_counts"]["shared_facts"] == 1, (run["last_error"], log.exists())
        statuses = client.get(prefix + "status?profile=coach").raise_for_status().json()
        assert {r["bot_slug"] for r in statuses} == {"default", "coach", "study-tutor", "ext-bot"}
        assert skipped in statuses and run in statuses
        assert client.get(HEALTH).json()["health"]["distiller"]["status"] == "ok"
        before = log.read_text()
        assert client.post(prefix + "run?profile=default").json()["last_status"] == "skipped"
        assert log.read_text() == before
        for _ in range(2):
            issued = client.post("/api/webapp/socket-ticket?socket=gateway")
            assert issued.status_code == 200 and issued.headers["cache-control"] == "no-store"
            ticket = issued.json()["ticket"]
            protocols = ["hermes-gateway-v1", f"hermes-gateway-ticket.{ticket}"]
            ping(socket, origin, protocols)
            with pytest.raises(InvalidStatus) as denied:
                ping(socket, origin, protocols)
            assert denied.value.response.status_code == 403

        assert client.get(f"{base}/models").json()["data"][0]["id"] == "fake-model"
        result = client.post(f"{base}/chat/completions", json={
            "model": "fake-model", "messages": [{"role": "user", "content": "summarize"}],
        })
        assert result.status_code == 200
        assert result.json()["choices"][0]["message"]["content"].startswith("## Synthetic summary")
        assert json.loads(log.read_text().splitlines()[-1])["path"] == "/v1/chat/completions"


def exercise_personal_api(client, home):
    from personal_plugin.tests.test_proactive import subscription

    def call(method, path, data=None, status=200):
        response = client.request(method, "/api/plugins/hermes-personal" + path, json=data)
        assert response.status_code == status, (path, response.text[:600])
        return response.json()

    platforms = call("GET", "/connectors/platforms")
    assert {row["platform"] for row in platforms} == {"reddit", "x", "bilibili", "douyin"}
    assert call("GET", "/connectors/cache") == []
    invalid = call("POST", "/connectors/fetch", {"url": "https://example.org/private"}, 400)
    assert invalid["code"] == "unsupported_url" and invalid["user_action"] and not invalid["retryable"]
    path = "/connectors/subscriptions"
    sub = call("POST", path, {"platform": "reddit", "target": "r/ML", "enabled": False})
    assert call("GET", path) == [sub]
    assert call("POST", path + "/poll")["checked"] == 0
    assert call("DELETE", path + "/" + str(sub["id"])) == sub
    assert call("GET", path) == []
    assert len(call("GET", "/studio/presets")) >= 6
    bp = call("POST", "/studio/blueprint", {"preset_id": "study-tutor"})
    assert call("POST", "/studio/bots", {"blueprint": bp})["slug"] == "study-tutor"
    welcome = call("GET", "/chat/history?profile=study-tutor")["messages"]
    assert len(welcome) == 1 and welcome[0]["role"] == "assistant" and "学习导师" in welcome[0]["text"]
    denied = call("POST", "/connectors/fetch?profile=study-tutor", {"url": "https://x.com/user/status/1"}, 403)
    assert denied["code"] == "policy_denied" and denied["platform"] == "x"
    call("POST", "/studio/bots", {"blueprint": bp}, 422)
    call("POST", "/studio/bots/study-tutor/clone", {"new_slug": "coach"})
    assert call("GET", "/chat/history?profile=coach")["messages"] == []
    assert {b["slug"] for b in call("GET", "/studio/bots")} == {"default", "coach", "study-tutor"}

    # Externally created profile lacking hermes-personal returns 404 until attach-plugin heals it
    ext = home / "profiles" / "ext-bot"
    ext.mkdir(parents=True)
    (ext / "config.yaml").write_text("plugins:\n  enabled: []\n")
    call("GET", "/chat/history?profile=ext-bot", status=404)
    attached = call("POST", "/studio/bots/ext-bot/attach-plugin", {"force": False})
    assert attached["plugin_enabled"] is True and attached["changed"] is True
    assert call("GET", "/chat/history?profile=ext-bot")["messages"] == []
    boot = call("GET", "/chat/bootstrap?limit=20")
    assert set(boot["bots"]) >= {"default", "study-tutor", "coach", "ext-bot"}
    assert len(boot["bots"]["study-tutor"]["messages"]) == 1
    assert boot["bots"]["default"]["preview"] == "是否需要介入：当前无异常告警"
    call("GET", "/chat/bootstrap?profile=coach", status=403)

    # Pinned messages & file preview/tree/raw relative assets on live gateway
    pin = call("POST", "/chat/pins", {"content": "核心讲义结论", "message_id": "row-99", "author": "assistant"})
    assert call("GET", "/chat/pins")["items"][0]["id"] == pin["id"]
    call("DELETE", f"/chat/pins/{pin['id']}")
    assert call("GET", "/chat/pins")["items"] == []

    notes = home / "workspace" / "course"
    (notes / "img").mkdir(parents=True)
    doc = notes / "lec.md"
    doc.write_text("# Lecture 1\n\n![slide](img/s.png)\n", encoding="utf-8")
    (notes / "img" / "s.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    tree = call("GET", "/files/tree?dir=workspace/course")
    assert any(e["name"] == "lec.md" for e in tree["entries"])
    prev_resp = client.get("/api/plugins/hermes-personal/files/preview", params={"path": str(doc)})
    assert prev_resp.status_code == 200 and prev_resp.json()["toc"][0]["text"] == "Lecture 1"
    etag = prev_resp.headers["etag"]
    assert client.get("/api/plugins/hermes-personal/files/preview", params={"path": str(doc)}, headers={"If-None-Match": etag}).status_code == 304
    raw_resp = client.get("/api/plugins/hermes-personal/files/raw", params={"path": "img/s.png", "base": str(doc)})
    assert raw_resp.status_code == 200 and raw_resp.content.startswith(b"\x89PNG")
    assert client.get("/api/plugins/hermes-personal/files/preview", params={"path": str(home / ".env")}).status_code == 403

    fact = call("POST", "/memory/shared-core/facts", {"category": "goal", "title": "math", "content": "exam"})
    event = call("POST", "/memory/shared-core/events", {"title": "final", "event_time": "2032-03-02T10:00:00Z"})
    assert call("GET", "/memory/shared-core") == {"facts": [fact], "events": [event]}
    call("DELETE", f"/memory/shared-core/facts/{fact['id']}")
    call("DELETE", f"/memory/shared-core/events/{event['id']}")
    assert call("GET", "/memory/shared-core") == {"facts": [], "events": []}
    share = {"topic": "exam", "summary": "tomorrow token=secret", "target_bots": ["default"]}
    item = call("POST", "/memory/team-events", share)
    assert "secret" not in item["summary"]
    assert call("GET", "/suggestions")[0]["source"] == "team_event"
    call("POST", f"/memory/team-events/{item['id']}/revoke")
    assert call("GET", "/memory/team-events")[0]["revoked_at"]
    memory = {"topic_key": "route", "content": "by train"}
    saved = call("POST", "/memory/private/facts", memory)
    assert call("GET", "/memory/private")["facts"] == [saved]
    assert call("GET", "/memory/private?profile=coach")["facts"] == []
    call("POST", "/memory/private/facts?profile=coach", {"topic_key": "study", "content": "algebra"})
    assert call("GET", "/memory/private")["facts"] == [saved]
    call("POST", f"/memory/private/facts/{saved['id']}/forget")
    call("POST", "/memory/private/rollback", {"version": saved["version"]})
    assert call("GET", "/memory/private")["facts"] == []
    call("POST", "/memory/private/facts", memory, 422)

    task = {"target_bot": "coach", "goal": "explain", "artifacts": ["MEDIA:/tmp/example"]}
    call("POST", "/handoffs/dispatch", {**task, "target_bot": "missing"}, 404)
    current = call("POST", "/handoffs/dispatch", task)
    call("POST", "/handoffs/todo", task)
    assert len(call("GET", "/handoffs")) == 2
    path = f"/handoffs/{current['id']}"
    call("POST", path + "/status", {"status": "completed"}, 422)
    call("POST", path + "/status", {"status": "running"})
    call("POST", path + "/status", {"status": "completed", "result_summary": "ok"})
    assert "ok" in call("POST", path + "/bring-back")["card"]

    signal = {"title": "notice", "body": "updated"}
    assert call("POST", "/proactive/evaluate", signal)["route"] == "inbox"
    assert call("POST", "/proactive/evaluate", signal)["route"] == "suppressed"
    key = call("GET", "/proactive/inbox")[0]["id"]
    assert call("POST", f"/proactive/inbox/{key}/read")["read_at"]
    call("POST", f"/proactive/inbox/{key}/dismiss")
    assert not call("GET", "/proactive/inbox")
    assert call("POST", "/proactive/evaluate", {**signal, "is_error": True})["route"] == "urgent"
    call("PUT", "/proactive/preferences", {"start_hour": 19, "timezone": "UTC"})
    assert call("GET", "/proactive/preferences")["start_hour"] == 19
    call("PUT", "/proactive/preferences", {"timezone": "Invalid/Place"}, 422)
    routine = call("GET", "/proactive/routines")[0]
    path = f"/proactive/routines/{routine['id']}"
    call("PATCH", path, {"enabled": True}, 422)
    path += "?profile=" + routine["bot"]
    active = call("PATCH", path, {"enabled": True})
    assert active["enabled"] and active["state"] == "scheduled" and active["next_run_at"]
    assert call("PATCH", path, {"enabled": False})["state"] == "paused"
    data = subscription()
    assert call("GET", "/proactive/push/status")["public_key"]
    assert call("POST", "/proactive/push/subscribe", data)["subscriptions"] == 1
    assert call("GET", "/proactive/health")["push"]["status"] == "ok"
    call("DELETE", "/proactive/push/subscribe", {"endpoint": data["endpoint"]})
    assert call("POST", "/proactive/push/test")["status"] == "no_subscriptions"


def test_quickstart_smoke(tmp_path):
    home = tmp_path / "demo"
    completed = subprocess.run([sys.executable, "-m", "personal_plugin.quickstart", "--smoke", "--home", str(home)],
                               cwd=Path(__file__).resolve().parents[2], timeout=100, text=True, capture_output=True,
                               check=False, env={**os.environ, "UV_DEFAULT_INDEX": "https://pypi.org/simple"})
    assert completed.returncode == 0, completed.stderr
    assert "PASS / personal-web 200 | anonymous 401 | login 200 | health 200 | platforms 200" in completed.stdout
    assert (home / "plugins/hermes-personal").is_symlink()
