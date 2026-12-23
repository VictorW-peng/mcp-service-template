import os
import shutil
from scripts.development_copy import copy_project
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "overrides",
    [
        {"SECURITY_BEARER_TOKEN": ""},
        {"OBSERVABILITY_METRICS_TOKEN": "private-marker"},
        {"NACOS_ENABLED": "true"},
        {"OBSERVABILITY_AUDIT_HMAC_SECRET": "short"},
        {"APP_ENV": "test"},
        {"MCP_ALLOWED_HOSTS": "[]"},
        {"SERVER_HOST": "999.999.999.999"},
        {"MCP_ALLOWED_HOSTS": '["example.org:65536"]'},
        {"MCP_ALLOWED_ORIGINS": '["https://example.org:bogus"]'},
        {},
    ],
)
def test_production_check(tmp_path, overrides):
    copy_project(ROOT, tmp_path)
    if (ROOT / "application.json").exists():
        shutil.copyfile(ROOT / "application.json", tmp_path / "application.json")
        # Derived applications have their own production credentials and dependencies.
        modules = tmp_path / "src/app/modules"
        shutil.copyfile(ROOT / "tests/support/beta.py", modules / "beta.py")
        shutil.copyfile(ROOT / "tests/support/warehouse.py", modules / "warehouse.py")
        (modules / "application.py").write_text(
            "from app.extensions import BusinessApp\nfrom .warehouse import register_shared\nfrom .beta import module\napplication=BusinessApp((module,),register_shared_resources=register_shared)\n"
        )

    env = dict(
        os.environ,
        APP_ENV="production",
        PYTHONPATH=str(tmp_path / "src"),
        SECURITY_BEARER_TOKEN="private-marker",
        OBSERVABILITY_METRICS_TOKEN="metrics-only",
    )
    env.update(overrides)
    proc = subprocess.run(
        [sys.executable, "-m", "app.core.preflight"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == (1 if overrides else 0), proc.stderr
    assert "private-marker" not in proc.stdout + proc.stderr
    assert "Traceback" not in proc.stderr
