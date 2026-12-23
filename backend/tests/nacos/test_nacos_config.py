from app.core.config import Settings, nacos_problems


def enabled(**overrides):
    values = {
        "nacos_enabled": True,
        "nacos_server_addr": "10.0.0.10:8848",
        "nacos_username": "registrar",
        "nacos_password": "secret",
        "nacos_public_host": "10.0.0.20",
        "mcp_allowed_hosts": ["127.0.0.1:*", "10.0.0.20:*"],
    }
    values.update(overrides)
    return Settings.model_validate(values)


def test_nacos_is_disabled_by_default():
    assert Settings().nacos_enabled is False
    assert nacos_problems(Settings()) == []


def test_disabled_settings_never_report_problems():
    assert nacos_problems(Settings(nacos_enabled=False)) == []


def test_enabled_settings_report_every_missing_field():
    problems = nacos_problems(Settings(nacos_enabled=True))
    assert any("NACOS_SERVER_ADDR" in item for item in problems)
    assert any("NACOS_USERNAME" in item for item in problems)
    assert any("NACOS_PASSWORD" in item for item in problems)
    assert any("NACOS_PUBLIC_HOST" in item for item in problems)


def test_loopback_public_host_is_rejected():
    for host in ("127.0.0.1", "localhost", "::1"):
        problems = nacos_problems(
            enabled(nacos_public_host=host, mcp_allowed_hosts=["127.0.0.1:*", "localhost:*"])
        )
        assert any("回环" in item for item in problems)


def test_complete_settings_have_no_problems():
    assert nacos_problems(enabled()) == []


def test_password_is_secret_in_repr():
    password = "nacos-password-marker-R02"
    settings = enabled(nacos_password=password)
    assert settings.nacos_password_value == password
    assert password not in repr(settings)
