"""Unit tests for per-bot pinned messages and sandboxed file preview/browser."""

from types import SimpleNamespace

import pytest

from personal_plugin import pin_message
from personal_plugin.dashboard.files import build_preview_payload, list_workspace_tree, resolve_readable_file
from personal_plugin.pins import MAX_PINS, Pins


def test_pins_cap_idempotency_redaction_and_tool(tmp_path):
    store = Pins(tmp_path)
    assert store.list() == {"items": [], "max_pins": MAX_PINS}
    for i in range(MAX_PINS):
        saved = store.pin(f"关键结论 #{i}", message_id=f"m-{i}", author="assistant")
        assert saved["message_id"] == f"m-{i}"
    # Idempotent update of an existing message_id does not trip the cap.
    updated = store.pin("关键结论 #0（更新）", message_id="m-0", author="assistant")
    assert updated["excerpt"] == "关键结论 #0（更新）"
    assert len(store.list()["items"]) == MAX_PINS

    with pytest.raises(ValueError, match=f"最多置顶 {MAX_PINS} 条"):
        store.pin("第六条超出上限", message_id="m-overflow")

    with pytest.raises(ValueError, match="cannot be pinned"):
        store.pin('[Cronjob "daily"] internal', author="user")

    removed = store.unpin("m-1")
    assert removed["removed"] is True and len(store.list()["items"]) == MAX_PINS - 1

    # SDK tool path
    call = SimpleNamespace(services=SimpleNamespace(profile_home=tmp_path))
    tool_res = pin_message(call, content="MEDIA:/tmp/lecture.md\n重点讲义", message_id="m-tool")
    assert tool_res["pinned_by"] == "assistant" and tool_res["message_id"] == "m-tool"
    assert len(store.list()["items"]) == MAX_PINS


def test_workspace_tree_preview_relative_assets_and_sandbox(tmp_path):
    ws = tmp_path / "workspace" / "notes"
    imgs = ws / "images"
    imgs.mkdir(parents=True)
    md = ws / "lecture.md"
    md.write_text("# 标题一\n\n正文内容\n\n## 子标题\n\n![图1](images/fig.png)\n", encoding="utf-8")
    fig = imgs / "fig.png"
    fig.write_bytes(b"\x89PNG\r\n\x1a\n")
    (tmp_path / ".env").write_text("SECRET=1", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("model: x", encoding="utf-8")
    (tmp_path / "state.db").write_bytes(b"sqlite")

    root_tree = list_workspace_tree(tmp_path)
    assert [e["name"] for e in root_tree["entries"]] == ["workspace"]

    sub_tree = list_workspace_tree(tmp_path, "workspace/notes")
    names = {e["name"] for e in sub_tree["entries"]}
    assert names == {"images", "lecture.md"}

    found = list_workspace_tree(tmp_path, "", "lecture")
    assert [e["rel_path"] for e in found["entries"]] == ["workspace/notes/lecture.md"]

    payload, etag = build_preview_payload(tmp_path, str(md))
    assert payload["kind"] == "markdown" and etag.startswith('"')
    assert [item["text"] for item in payload["toc"]] == ["标题一", "子标题"]

    resolved = resolve_readable_file(tmp_path, "images/fig.png", base=str(md))
    assert resolved == fig.resolve()

    # Sandbox blocks secrets, databases, .ssh, sibling profiles, and traversal escapes
    for forbidden in (".env", "config.yaml", "state.db", "../../.env"):
        with pytest.raises(PermissionError):
            resolve_readable_file(tmp_path, forbidden, base=str(md))
    ssh = tmp_path / ".ssh" / "id_rsa"
    ssh.parent.mkdir()
    ssh.write_text("private", encoding="utf-8")
    with pytest.raises(PermissionError):
        resolve_readable_file(tmp_path, str(ssh))
    other = tmp_path / "profiles" / "sibling"
    other.mkdir(parents=True)
    secret_note = other / "note.md"
    secret_note.write_text("sibling private", encoding="utf-8")
    bot_a = tmp_path / "profiles" / "bot-a"
    bot_a.mkdir(parents=True)
    with pytest.raises(PermissionError):
        resolve_readable_file(bot_a, str(secret_note))
    with pytest.raises(PermissionError):
        resolve_readable_file(tmp_path, "/etc/passwd")

    # Cross-profile owner access allowed only from default, denied from secondary
    from personal_plugin.dashboard.files import _scoped_home

    assert _scoped_home(tmp_path, "bot-a") == bot_a
    with pytest.raises(PermissionError):
        _scoped_home(bot_a, "sibling")
