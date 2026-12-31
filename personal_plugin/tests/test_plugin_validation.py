"""Exercise upstream admission, including SDK declaration drift and private imports."""

from pathlib import Path

from hermes_cli.plugin_validate import validate_plugin_dir


def test_personal_sdk_admission():
    report = validate_plugin_dir(Path(__file__).resolve().parents[1], require_sdk=True)
    assert report.ok, report.failures
    assert not report.warnings, report.warnings


def test_dashboard_private_warning_fails_gate(tmp_path):
    import shutil

    import pytest

    from scripts.verify_personal import plugin

    source = Path(__file__).resolve().parents[1]
    directory = tmp_path / "fixture"
    directory.mkdir()
    shutil.copytree(source, directory, dirs_exist_ok=True, ignore=shutil.ignore_patterns("tests", "__pycache__", "dashboard"))
    dashboard = directory / "dashboard"
    dashboard.mkdir()
    (dashboard / "plugin_api.py").write_text("from hermes_cli.web_server import app\n")
    # Dashboard code is exempt from the SDK-only check. A warning alone must still fail.
    with pytest.raises(ValueError, match="private core imports"):
        plugin(directory)
