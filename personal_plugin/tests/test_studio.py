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
    }
    assert (target / "SOUL.md").read_text() == "updated persona"
    data = json.loads((target / "personal-data/blueprint.json").read_text())
    assert data["display_name"] == "助教" and data["recommended_skills"] == bp.recommended_skills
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
