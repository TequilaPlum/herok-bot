"""Create profiles from an allowlist. Never traverse a source profile to copy it."""

import json
import re
import shutil
from dataclasses import asdict, replace
from pathlib import Path

from pydantic import TypeAdapter
from ruamel.yaml import YAML

from ..proactive.inbox import Center
from ..redact import contains_hard_secret, redact_text
from ..storage import encode, private_root, profiles_root, shared_root
from .blueprints import BotBlueprint, generate_blueprint


def _profiles(home):
    folder = profiles_root(home) / "profiles"
    if folder.is_symlink():
        raise ValueError("Invalid profiles directory")
    return folder


def bot_home(home, slug):
    if slug == "default":
        return profiles_root(home)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", slug):
        raise ValueError("Invalid profile name")
    bot = _profiles(home) / slug
    if bot.is_symlink() or not bot.is_dir():
        raise LookupError("Unknown bot")
    return bot


def read_blueprint(home):
    path = private_root(home) / "blueprint.json"
    if path.is_symlink():
        raise ValueError("Invalid blueprint path")
    if path.is_file():
        return TypeAdapter(BotBlueprint).validate_json(path.read_bytes())


def bot_tags(home):
    blueprint = read_blueprint(home)
    return blueprint.shared_memory_tags if blueprint else []


def _profile_meta(path: Path) -> tuple[str | None, str | None]:
    meta_file = path / "profile.yaml"
    if not meta_file.is_file() or meta_file.is_symlink():
        return None, None
    try:
        data = YAML(typ="safe").load(meta_file) or {}
    except Exception:
        return None, None
    if not isinstance(data, dict):
        return None, None
    ui = (data.get("ui_meta") or {}).get("hermes-bots") if isinstance(data.get("ui_meta"), dict) else None
    title = (
        data.get("display_name")
        or (ui.get("title") if isinstance(ui, dict) else None)
    )
    desc = (
        data.get("description")
        or (ui.get("description") if isinstance(ui, dict) else None)
    )
    return (
        title.strip() if isinstance(title, str) and title.strip() else None,
        desc.strip() if isinstance(desc, str) and desc.strip() else None,
    )


def list_bots(home):
    folder = _profiles(home)
    names = (
        sorted(
            p.name
            for p in folder.iterdir()
            if p.is_dir()
            and not p.is_symlink()
            and p.name != "default"
            and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", p.name)
        )
        if folder.exists()
        else []
    )
    bots = []
    for name in ["default", *names]:
        path = bot_home(home, name)
        bp = read_blueprint(path)
        meta_title, meta_desc = _profile_meta(path)
        bp_dict = asdict(bp) if bp else None
        if bp_dict is None and meta_desc:
            soul_path = path / "SOUL.md"
            soul_text = (
                soul_path.read_text(encoding="utf-8", errors="replace")[:2000]
                if soul_path.is_file() and not soul_path.is_symlink()
                else ""
            )
            bp_dict = asdict(
                replace(
                    generate_blueprint("", "custom"),
                    slug=name,
                    display_name=meta_title or name,
                    role_summary=meta_desc,
                    soul_markdown=soul_text or meta_desc,
                )
            )
        bots.append(
            dict(
                slug=name,
                display_name=bp.display_name if bp else (meta_title or name),
                blueprint=bp_dict,
                has_soul=(path / "SOUL.md").is_file(),
                skills_count=len(bp.recommended_skills) if bp else 0,
                trigger_count=len(bp.proactive_triggers) if bp else 0,
            )
        )
    return bots


def _safe_model(home):
    config = Path(home) / "config.yaml"
    if not config.is_file() or config.is_symlink():
        return {}
    model = (YAML(typ="safe").load(config) or {}).get("model", {})
    if not isinstance(model, dict):
        return {}
    return {
        k: v
        for k, v in model.items()
        if k in ("default", "provider")
        and isinstance(v, str)
        and re.fullmatch(r"[\w./:-]{1,128}", v)
        and not contains_hard_secret(v)
    }


def forge_bot(home, blueprint: BotBlueprint, inherit_model=False):
    slug = blueprint.slug
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,31}", slug) or slug in {
        "default",
        "hermes",
        "root",
        "sudo",
        "tmp",
        "test",
    }:
        raise ValueError("Invalid or reserved bot slug")
    payload = asdict(blueprint)
    if contains_hard_secret(encode(payload)):
        raise ValueError("Remove credentials before creating a bot")
    config = {"plugins": {"enabled": ["hermes-personal"]}}
    if inherit_model and (model := _safe_model(home)):
        config["model"] = model
    path = _profiles(home) / slug
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("Bot already exists") from exc
    try:
        private_root(path).mkdir(mode=0o700)
        (private_root(path) / "blueprint.json").write_text(encode(payload), encoding="utf-8")
        (path / "SOUL.md").write_text(blueprint.soul_markdown, encoding="utf-8")
        (path / "plugins").mkdir()
        (path / "plugins" / "hermes-personal").symlink_to(
            Path(__file__).resolve().parents[1], target_is_directory=True
        )
        (path / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
        Center(shared_root(home)).register(slug, blueprint.proactive_triggers)
    except Exception:
        shutil.rmtree(path)
        raise
    return payload


def clone_bot(home, source_slug, new_slug, new_display_name=None):
    source = bot_home(home, source_slug)
    bp = read_blueprint(source) or generate_blueprint("", "custom")
    soul = source / "SOUL.md"
    if soul.is_symlink():
        raise ValueError("Invalid SOUL path")
    text = redact_text(soul.read_text(encoding="utf-8")) if soul.exists() else bp.soul_markdown
    return forge_bot(
        home,
        replace(
            bp,
            slug=new_slug,
            display_name=new_display_name or bp.display_name,
            soul_markdown=text,
            proactive_triggers=[replace(item, enabled=False) for item in bp.proactive_triggers],
        ),
    )
