import pytest
from pydantic import ValidationError

from app.core.config import Settings, load_settings


def test_single_program_defaults():
    settings = Settings()
    assert settings.server.port == 18082
    assert settings.excel.enabled and settings.pdf.enabled
    assert not hasattr(settings.mcp, "services_dir")


@pytest.mark.parametrize("environment", ["dev", "qa", "staging"])
def test_unsupported_environments(environment):
    with pytest.raises(ValidationError):
        Settings(app={"env": environment})


@pytest.mark.parametrize("fields", [{"app": {"env": "production"}}, {"app": {"env": "test"}}, {"server": {"host": "0.0.0.0"}}])
def test_exposed_listener_requires_token(fields):
    with pytest.raises(ValidationError, match="BEARER_TOKEN"):
        Settings(**fields)


def test_environment_overrides_selected_file(tmp_path, monkeypatch):
    import app.core.config as config

    monkeypatch.setattr(config, "SERVICE_ROOT", tmp_path)
    (tmp_path / ".env.production").write_text(
        'APP__ENV=production\nSECURITY__BEARER_TOKEN=test-token\nSERVER__PORT=19000\n'
        'EXCEL__MAX_READ_ROWS=120\nPDF__OCR_ENABLED=false\n', encoding="utf-8"
    )
    monkeypatch.setenv("APP__ENV", "production")
    monkeypatch.setenv("SERVER__PORT", "19001")
    settings = load_settings()
    assert settings.server.port == 19001
    assert settings.excel.max_read_rows == 120
    assert not settings.pdf.ocr_enabled
    assert "test-token" not in repr(settings)


def test_environment_templates_cover_all_settings():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    expected = {
        f"{group.upper()}__{name.upper()}"
        for group, field in Settings.model_fields.items()
        for name in field.annotation.model_fields
    }
    for environment in ("local", "test", "production"):
        path = root / f".env.{environment}"
        lines = path.read_text(encoding="utf-8").splitlines()
        actual = set()
        for index, line in enumerate(lines):
            if line and not line.startswith("#"):
                actual.add(line.split("=", 1)[0])
                assert index > 0 and lines[index - 1].startswith("#")
        assert actual == expected
        parsed = Settings(_env_file=path, security={"bearer_token": "template-test-token"})
        assert parsed.app.env == environment
