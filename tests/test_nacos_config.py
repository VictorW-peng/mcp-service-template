from app.core.config import NacosSettings, Settings


def enabled(**overrides):
    values = {
        "enabled": True,
        "server_addr": "10.0.0.10:8848",
        "username": "registrar",
        "password": "secret",
        "public_host": "10.0.0.20",
    }
    values.update(overrides)
    return NacosSettings(**values)


def test_nacos_is_disabled_by_default():
    assert Settings().nacos.enabled is False
    assert Settings().nacos.problems() == []


def test_disabled_settings_never_report_problems():
    assert NacosSettings(enabled=False).problems() == []


def test_enabled_settings_report_every_missing_field():
    problems = NacosSettings(enabled=True).problems()
    assert any("NACOS__SERVER_ADDR" in item for item in problems)
    assert any("NACOS__USERNAME" in item for item in problems)
    assert any("NACOS__PASSWORD" in item for item in problems)
    assert any("NACOS__PUBLIC_HOST" in item for item in problems)


def test_loopback_public_host_is_rejected():
    for host in ("127.0.0.1", "localhost", "::1"):
        problems = enabled(public_host=host).problems()
        assert any("回环" in item for item in problems)


def test_complete_settings_have_no_problems():
    assert enabled().problems() == []


def test_password_is_secret_in_repr():
    assert "secret" not in repr(enabled())
