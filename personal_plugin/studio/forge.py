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
from .blueprints import BotBlueprint, default_greeting, generate_blueprint


def _plugin_status(path: Path) -> tuple[bool, bool]:
    cfg_path = path / "config.yaml"
    if not cfg_path.is_file() or cfg_path.is_symlink():
        return False, False
    try:
        data = YAML(typ="safe").load(cfg_path) or {}
    except Exception:  # health: allow BLE001 -- corrupted yaml must not crash roster listing
        return False, False
    plugins = data.get("plugins") if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return False, False
    enabled = plugins.get("enabled") if isinstance(plugins.get("enabled"), list) else []
    disabled = plugins.get("disabled") if isinstance(plugins.get("disabled"), list) else []
    if "hermes-personal" in disabled:
        return False, True
    return ("hermes-personal" in enabled), False


def ensure_plugin_enabled(home: Path, slug: str, *, force: bool = False) -> dict:
    """Safely attach hermes-personal to an existing profile created outside Studio."""
    path = bot_home(home, slug)
    if slug == "default":
        return {"slug": slug, "plugin_enabled": True, "changed": False, "disabled": False}
    cfg_path = path / "config.yaml"
    if cfg_path.is_symlink():
        raise ValueError("Invalid config.yaml path")
    yaml = YAML()
    yaml.preserve_quotes = True
    data = yaml.load(cfg_path) if cfg_path.is_file() else {}
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("Invalid config.yaml structure")
    plugins = data.get("plugins")
    if plugins is None:
        plugins = {}
        data["plugins"] = plugins
    if not isinstance(plugins, dict):
        raise ValueError("Invalid plugins config")
    disabled = list(plugins.get("disabled") or []) if isinstance(plugins.get("disabled"), list) else []
    if "hermes-personal" in disabled and not force:
        return {"slug": slug, "plugin_enabled": False, "changed": False, "disabled": True}
    changed = False
    if "hermes-personal" in disabled and force:
        plugins["disabled"] = [item for item in disabled if item != "hermes-personal"]
        changed = True
    enabled = list(plugins.get("enabled") or []) if isinstance(plugins.get("enabled"), list) else []
    if "hermes-personal" not in enabled:
        enabled.append("hermes-personal")
        plugins["enabled"] = enabled
        changed = True
    plugins_dir = path / "plugins"
    if plugins_dir.is_symlink():
        raise ValueError("Invalid plugins directory")
    plugins_dir.mkdir(exist_ok=True)
    link = plugins_dir / "hermes-personal"
    if not link.exists() and not link.is_symlink():
        link.symlink_to(Path(__file__).resolve().parents[1], target_is_directory=True)
        changed = True
    if changed or not cfg_path.is_file():
        tmp = cfg_path.with_suffix(".yaml.tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            yaml.dump(data, handle)
        if cfg_path.is_file():
            tmp.chmod(cfg_path.stat().st_mode & 0o777)
        else:
            tmp.chmod(0o600)
        tmp.replace(cfg_path)
    return {"slug": slug, "plugin_enabled": True, "changed": changed, "disabled": False}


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
                plugin_enabled=True if name == "default" else _plugin_status(path)[0],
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


def forge_bot(home, blueprint: BotBlueprint, inherit_model=False, *, ensure_greeting: bool = True):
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
    if ensure_greeting and not blueprint.opening_greeting.strip():
        blueprint = replace(
            blueprint,
            opening_greeting=default_greeting(blueprint.display_name, blueprint.role_summary),
        )
    elif blueprint.opening_greeting:
        blueprint = replace(blueprint, opening_greeting=redact_text(blueprint.opening_greeting.strip())[:1200])
    payload = asdict(blueprint)
    if contains_hard_secret(encode(payload)):
        raise ValueError("Remove credentials before creating a bot")
    config = {"plugins": {"enabled": ["hermes-personal"]}}
    if inherit_model and (model := _safe_model(home)):
        config["model"] = model
    profile_meta = {
        "name": slug,
        "display_name": blueprint.display_name,
        "description": blueprint.role_summary,
    }
    path = _profiles(home) / slug
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("Bot already exists") from exc
    try:
        private_root(path).mkdir(mode=0o700)
        (private_root(path) / "blueprint.json").write_text(encode(payload), encoding="utf-8")
        (path / "SOUL.md").write_text(blueprint.soul_markdown, encoding="utf-8")
        yaml = YAML()
        with (path / "profile.yaml").open("w", encoding="utf-8") as handle:
            yaml.dump(profile_meta, handle)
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
            opening_greeting="",
        ),
        ensure_greeting=False,
    )
