import hashlib
import json
import re
from pathlib import Path
import tarfile

import pytest

from scripts import build_artifact as builder

ROOT = Path(__file__).resolve().parents[1]


def test_real_source_artifact_is_complete_and_has_no_independent_services():
    files = builder.release_files(ROOT)
    business = ROOT / "src/app/modules"
    expected = {
        path.relative_to(ROOT).as_posix()
        for path in business.rglob("*.py")
        if "tests" not in path.relative_to(business).parts
    }
    assert "src/app/modules/application.py" in expected
    assert expected <= files.keys()
    assert "src/app/core/nacos/registry.py" in files
    assert "scripts/verify_observability.py" not in files
    assert "src/app/observability/audit.py" in files
    assert "dev.sh" in files and "dev.ps1" in files
    assert "scripts/linux/service.sh" in files
    assert "scripts/windows/process-job.cs" in files
    assert all(f".env.{environment}" in files for environment in ("local", "test", "production"))
    assert not any(name.endswith(".local.local") for name in files)
    assert not any("tests" in Path(name).parts for name in files)
    assert not any(
        "mcp-services" in name or ".runtime" in name or ".venv" in name for name in files
    )
    assert not (ROOT / "src/mcp-services").exists()
    assert not (ROOT / "build").exists()


def test_deterministic_artifact_and_checksum(tmp_path):
    for name in builder.ROOT_FILES:
        (tmp_path / name).write_text("placeholder\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname="warehouse-mcp"\nversion="0.1.0"\n')
    (tmp_path / "template.json").write_text('{"name":"warehouse-mcp","version":"0.1.0"}')
    for name in builder.SOURCE_DIRECTORIES:
        (tmp_path / name).mkdir()
    for env in ("local", "test", "production"):
        path = tmp_path / f".env.{env}"
        source = (ROOT / path.name).read_text(encoding="utf-8")
        source = re.sub(
            r"(?m)^(APP_SERVICE_NAME|APP_SERVICE_VERSION|OBSERVABILITY_METRICS_NAMESPACE)=.*",
            r"\1=",
            source,
        )
        path.write_text(source, encoding="utf-8")
    (tmp_path / "src/test_equipment.py").write_text("pass\n")
    (tmp_path / "src/app.py").write_text("pass\n")
    (tmp_path / "src/.env.production").write_text("TOKEN=do-not-package\n")
    (tmp_path / ".env.test.local").write_text("TOKEN=do-not-package\n")
    (tmp_path / "standards").mkdir()
    (tmp_path / "standards/README.md").write_text("adopted standards\n")
    (tmp_path / "standards/private.key").write_text("do-not-package\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_not_for_runtime.py").write_text(
        "raise RuntimeError('do-not-package')\n"
    )
    (tmp_path / "scripts/windows/tests").mkdir(parents=True)
    (tmp_path / "scripts/windows/tests/control.tests.ps1").write_text("throw 'do-not-package'\n")
    config = tmp_path / ".env.production"
    original = config.read_bytes()
    config.write_bytes(original.replace(b"NACOS_PASSWORD=", b"NACOS_PASSWORD=private-marker"))
    with pytest.raises(ValueError, match="NACOS_PASSWORD") as exc:
        builder.build_artifact(tmp_path, "production")
    assert "private-marker" not in str(exc.value)
    assert not (tmp_path / "dist").exists()
    config.write_bytes(original)
    first = builder.build_artifact(tmp_path, "production").read_bytes()
    archive = builder.build_artifact(tmp_path, "production")
    assert archive.name == "warehouse-mcp-0.1.0-production.tar.gz"
    assert first == archive.read_bytes()
    app = tmp_path / "application.json"
    app.write_text(
        json.dumps(
            {
                "name": "equipment",
                "version": "1.2.3",
                "template": json.loads((tmp_path / "template.json").read_text()),
            }
        )
    )
    archive = builder.build_artifact(tmp_path, "production")
    assert archive.name == "equipment-1.2.3-production.tar.gz"
    app.write_text("{")
    with pytest.raises(ValueError, match="application.json"):
        builder.build_artifact(tmp_path, "production")
    with tarfile.open(archive) as bundle:
        files = {}
        for item in bundle:
            member = bundle.extractfile(item)
            assert member is not None
            files[item.name.split("/", 1)[1]] = member.read()
    manifest = files.pop("MANIFEST.sha256").decode()
    expected = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in manifest.splitlines()}
    assert "src/test_equipment.py" in files
    assert {"template.json", "application.json", "standards/README.md"} <= files.keys()
    assert expected == {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    assert not any("do-not-package" in str(data) for data in files.values())


def test_rejects_unknown_build_environment(tmp_path):
    with pytest.raises(ValueError):
        builder.build_artifact(tmp_path, "staging")
