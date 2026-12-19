import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.tool_contract import contract_snapshot_text
from scripts.contract_snapshot import build_snapshot, main

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "tests/contracts/demo-tools.json"


def run_cli(*args):
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(
            (
                "APP_",
                "SERVER_",
                "MCP_",
                "NACOS_",
                "SECURITY_",
                "OBSERVABILITY_",
                "DEMO_",
                "EQUIPMENT_",
                "SHARED_",
            )
        )
    }
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/contract_snapshot.py"), *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


def test_committed_snapshot_matches_the_current_tools_list():
    stored = SNAPSHOT.read_text(encoding="utf-8")
    snapshot = build_snapshot()
    assert json.loads(stored) == snapshot
    assert stored == contract_snapshot_text(snapshot)


def test_snapshot_contains_definition_version_and_protocol_fields():
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert snapshot["definition_version"] == "0.2.0"
    assert [tool["name"] for tool in snapshot["tools"]] == ["echo", "sum_numbers"]
    for tool in snapshot["tools"]:
        assert set(tool) == {
            "name",
            "title",
            "description",
            "inputSchema",
            "outputSchema",
            "annotations",
        }
        assert tool["description"].endswith("维护模块：demo")
        assert tool["annotations"]["readOnlyHint"] is True


def test_default_cli_check_passes_without_nacos():
    result = run_cli()
    assert result.returncode == 0, result.stderr
    assert "contract snapshot is current" in result.stdout


def test_check_mode_reports_a_diff_without_writing(tmp_path):
    path = tmp_path / "snapshot.json"
    original = SNAPSHOT.read_text(encoding="utf-8")
    changed = original.replace('"definition_version": "0.2.0"', '"definition_version": "9.9.9"')
    path.write_text(changed, encoding="utf-8")
    result = run_cli("--snapshot", str(path))
    assert result.returncode == 1
    assert "definition_version" in result.stdout
    assert path.read_text(encoding="utf-8") == changed


def test_write_mode_is_explicit_and_reproducible(tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_text("{}", encoding="utf-8")
    first = run_cli("--write", "--snapshot", str(path))
    assert first.returncode == 0, first.stderr
    assert path.read_text(encoding="utf-8") == SNAPSHOT.read_text(encoding="utf-8")
    second = run_cli("--write", "--snapshot", str(path))
    assert second.returncode == 0
    assert path.read_text(encoding="utf-8") == SNAPSHOT.read_text(encoding="utf-8")
    assert run_cli("--snapshot", str(path)).returncode == 0


def test_builder_uses_local_settings_with_nacos_disabled(monkeypatch):
    from app.core import application

    seen = {}
    original = application.create_app

    def spy(settings, **kwargs):
        seen["settings"] = settings
        seen["factory"] = kwargs["nacos_client_factory"]
        return original(settings, **kwargs)

    monkeypatch.setattr(application, "create_app", spy)
    snapshot = build_snapshot()
    assert snapshot["definition_version"] == "0.2.0"
    assert seen["settings"].app_env == "local"
    assert seen["settings"].nacos_enabled is False
    assert seen["settings"].nacos_required is False
    with pytest.raises(AssertionError):
        seen["factory"](seen["settings"])


def test_main_default_check_returns_zero(capsys):
    assert main([]) == 0
    assert "contract snapshot is current" in capsys.readouterr().out
