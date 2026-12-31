import json
from dataclasses import replace

import pytest
from ruamel.yaml import YAML

from personal_plugin.studio.blueprints import PRESETS, generate_blueprint
from personal_plugin.studio.forge import clone_bot, forge_bot, list_bots
from personal_plugin.proactive.inbox import Center
from personal_plugin.storage import shared_root


def test_offline_presets_and_creation_from_named_profile(tmp_path):
    assert {p.id for p in PRESETS} >= {
        "career-coach",
        "study-tutor",
        "daily-scout",
        "fitness-buddy",
        "mail-triage",
        "custom",
    }
    for preset in PRESETS:
        assert "share_to_team" in generate_blueprint("", preset.id).soul_markdown
    bp = generate_blueprint("帮我准备面试")
    assert bp == generate_blueprint("帮我准备面试", "career-coach")
    home = tmp_path / "profiles" / "source"
    home.mkdir(parents=True)
    (home / "config.yaml").write_text("model:\n  default: model-1\n  provider: host\n  api_key: secret\n")
    forge_bot(home, bp, inherit_model=True)
    target = tmp_path / "profiles" / bp.slug
    config = YAML(typ="safe").load(target / "config.yaml")
    assert config["model"] == {"default": "model-1", "provider": "host"}
    assert "secret" not in str(config)
    assert (target / "plugins" / "hermes-personal" / "plugin.yaml").is_file()
    assert [b["slug"] for b in list_bots(home)] == ["default", bp.slug, "source"]
    center = Center(shared_root(home))
    assert center.routines()[0]["enabled"] is False
    with pytest.raises(ValueError, match="exists"):
        forge_bot(home, bp)
    for slug in ["x", "../escape", "Mixed", "c" * 33, "default", "a_b"]:
        with pytest.raises(ValueError):
            forge_bot(home, replace(bp, slug=slug))


def test_clean_clone_only_copies_role_templates(tmp_path):
    bp = generate_blueprint("学习数学")
    forge_bot(tmp_path, bp)
    source = tmp_path / "profiles" / bp.slug
    for name in (
        "state.db",
        "MEMORY.md",
        "USER.md",
        "personal-data/private_memory.sqlite3",
        "sessions/private",
        "cron/jobs.json",
        "memories/USER.md",
        ".env",
    ):
        path = source / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("forbidden")
    (source / "SOUL.md").write_text("updated persona")
    center = Center(shared_root(tmp_path))
    center.edit(center.routines()[0]["id"], enabled=True)
    clone_bot(tmp_path, bp.slug, "math-two", "助教")
    target = source.parent / "math-two"
    assert {str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()} == {
        "SOUL.md",
        "config.yaml",
        "personal-data/blueprint.json",
        "profile.yaml",
    }
    assert (target / "SOUL.md").read_text() == "updated persona"
    data = json.loads((target / "personal-data/blueprint.json").read_text())
    assert data["display_name"] == "助教" and data["recommended_skills"] == bp.recommended_skills
    assert data["opening_greeting"] == ""
    assert not center.routines()[-1]["enabled"] and not center.routines()[-1]["last_run_at"]
    with pytest.raises(ValueError):
        clone_bot(tmp_path, "../source", "escape")


def test_refuse_symlinked_source_and_storage(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "alias").symlink_to(tmp_path)
    with pytest.raises(LookupError):
        clone_bot(tmp_path, "alias", "copy")
    (tmp_path / "personal-data").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        forge_bot(tmp_path, generate_blueprint("", "career-coach"))
    assert not (profiles / "career-coach").exists()


def test_attach_plugin_self_heals_external_profile_and_respects_opt_out(tmp_path):
    from personal_plugin.studio.forge import ensure_plugin_enabled

    ext = tmp_path / "profiles" / "diet-coach"
    ext.mkdir(parents=True)
    (ext / "config.yaml").write_text("model:\n  default: m1\nplugins:\n  enabled:\n    - google\n")
    (ext / "profile.yaml").write_text("name: diet-coach\ndisplay_name: 饮食起居管家\n")
    before = {b["slug"]: b for b in list_bots(tmp_path)}
    assert before["diet-coach"]["plugin_enabled"] is False

    res = ensure_plugin_enabled(tmp_path, "diet-coach")
    assert res == {"slug": "diet-coach", "plugin_enabled": True, "changed": True, "disabled": False}
    cfg = YAML(typ="safe").load(ext / "config.yaml")
    assert cfg["model"] == {"default": "m1"}
    assert cfg["plugins"]["enabled"] == ["google", "hermes-personal"]
    assert (ext / "plugins" / "hermes-personal" / "plugin.yaml").is_file()
    after = {b["slug"]: b for b in list_bots(tmp_path)}
    assert after["diet-coach"]["plugin_enabled"] is True

    # Respect explicit opt-out unless forced
    (ext / "config.yaml").write_text("plugins:\n  enabled: []\n  disabled:\n    - hermes-personal\n")
    denied = ensure_plugin_enabled(tmp_path, "diet-coach")
    assert denied == {"slug": "diet-coach", "plugin_enabled": False, "changed": False, "disabled": True}
    forced = ensure_plugin_enabled(tmp_path, "diet-coach", force=True)
    assert forced["plugin_enabled"] is True


def test_create_bot_tool_and_welcome_greeting(tmp_path):
    from types import SimpleNamespace

    from personal_plugin import create_bot
    from personal_plugin.dashboard.chat import read_history

    (tmp_path / "config.yaml").write_text("model:\n  default: demo-model\n  provider: demo\n")
    call = SimpleNamespace(services=SimpleNamespace(profile_home=tmp_path))
    created = create_bot(
        call,
        slug="diet-butler",
        display_name="饮食起居管家",
        role_summary="管理饮食、作息与每日打卡",
        opening_greeting="你好！我是你的饮食起居管家，先告诉我你今天吃了什么吧。",
    )
    assert created["slug"] == "diet-butler"
    assert created["plugin_enabled"] is True
    target = tmp_path / "profiles" / "diet-butler"
    assert (target / "profile.yaml").is_file()
    assert (target / "plugins" / "hermes-personal" / "plugin.yaml").is_file()

    empty_sessions = SimpleNamespace(list=lambda **_: [], lineage=lambda _: (), transcript=lambda *_, **__: [])
    history = read_history(empty_sessions, 80, home=target)
    assert len(history["messages"]) == 1
    assert history["messages"][0]["role"] == "assistant"
    assert "饮食起居管家" in history["messages"][0]["text"]
    assert "饮食起居管家" in history["preview"]
