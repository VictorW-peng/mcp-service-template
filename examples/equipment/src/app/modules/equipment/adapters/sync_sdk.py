"""Sync SDK gateway: every blocking call goes through run_blocking."""

from __future__ import annotations

from typing import Any

from app.extensions import CallRunner, DependencyError

from ..schemas import AlarmPage, DeviceStatusRecord
from .common import alarm_page_from_payload, classify_upstream_failure, parse_status


class SyncSdkEquipmentGateway:
    def __init__(self, sdk: Any, runner: CallRunner) -> None:
        self._sdk = sdk
        self._runner = runner

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        await self._runner.finish_with(self._close_now)

    async def _close_now(self) -> None:
        await self._runner.aclose()

    async def get_status(self, workshop_id: str, device_id: str) -> DeviceStatusRecord:
        try:
            payload = await self._runner.run_blocking(
                lambda: self._sdk.get_status(workshop_id, device_id)
            )
        except DependencyError:
            raise
        except Exception as error:
            raise classify_upstream_failure(error) from None
        return parse_status(payload, workshop_id, device_id)

    async def get_alarms(
        self, workshop_id: str, device_id: str, limit: int
    ) -> AlarmPage:
        try:
            payload = await self._runner.run_blocking(
                lambda: self._sdk.get_alarms(workshop_id, device_id, limit + 1)
            )
        except DependencyError:
            raise
        except Exception as error:
            raise classify_upstream_failure(error) from None
        return alarm_page_from_payload(payload, workshop_id, device_id, limit)
