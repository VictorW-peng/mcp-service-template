import asyncio

from app.core.resources import AppResources, CapabilityStatus


def test_resources_only_start_enabled_entries_and_close_in_reverse_order() -> None:
    events: list[str] = []
    resources = AppResources()
    resources.register(
        "disabled",
        enabled=False,
        start=lambda: events.append("start-disabled"),
        close=lambda: events.append("close-disabled"),
    )
    resources.register(
        "postgres",
        enabled=True,
        start=lambda: events.append("start-postgres"),
        close=lambda: events.append("close-postgres"),
    )
    resources.register(
        "llm",
        enabled=True,
        start=lambda: events.append("start-llm"),
        close=lambda: events.append("close-llm"),
    )

    asyncio.run(resources.start())
    assert resources.statuses() == {
        "disabled": CapabilityStatus.DISABLED.value,
        "postgres": CapabilityStatus.READY.value,
        "llm": CapabilityStatus.READY.value,
    }

    asyncio.run(resources.close())
    assert events == [
        "start-postgres",
        "start-llm",
        "close-llm",
        "close-postgres",
    ]


def test_resource_start_failure_is_isolated_and_sanitized() -> None:
    events: list[str] = []
    resources = AppResources()

    def fail_with_secret() -> None:
        raise RuntimeError("password=do-not-expose")

    resources.register("postgres", enabled=True, start=fail_with_secret, close=lambda: None)
    resources.register(
        "minio",
        enabled=True,
        start=lambda: events.append("start-minio"),
        close=lambda: events.append("close-minio"),
    )

    asyncio.run(resources.start())

    assert resources.statuses() == {
        "postgres": CapabilityStatus.ERROR.value,
        "minio": CapabilityStatus.READY.value,
    }
    assert "do-not-expose" not in (resources.error_message("postgres") or "")
    assert events == ["start-minio"]
