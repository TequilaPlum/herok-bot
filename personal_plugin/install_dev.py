"""Create an isolated dev home with the source plugin enabled. Never adopt an existing home."""

import json
from pathlib import Path
from tempfile import mkdtemp


def install_dev(parent: Path, *, model: dict[str, str] | None = None) -> Path:
    """Return a new HERMES_HOME below a test or development scratch directory."""
    home = Path(mkdtemp(prefix="personal-", dir=parent))
    plugins = home / "plugins"
    plugins.mkdir()
    name = "hermes-personal"
    (plugins / name).symlink_to(Path(__file__).resolve().parent, target_is_directory=True)
    config: dict[str, object] = {"plugins": {"enabled": [name]}}
    if model is not None:
        config["model"] = model
    # JSON is also YAML. No dependency on the host's config loader or active profile.
    (home / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
    return home
