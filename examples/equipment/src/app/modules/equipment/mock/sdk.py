"""Async and sync SDK-shaped data sources sharing the fixed equipment dataset."""

from __future__ import annotations

import asyncio
from typing import Any

from . import data


class AsyncEquipmentSDK:
    async def get_status(self, workshop_id: str, device_id: str) -> dict[str, Any] | None:
        await asyncio.sleep(0)
        return data.status_payload(workshop_id, device_id)

    async def get_alarms(
        self, workshop_id: str, device_id: str, limit: int
    ) -> dict[str, Any]:
        await asyncio.sleep(0)
        rows = data.alarm_rows(workshop_id, device_id)
        return {"items": rows[:limit], "has_more": len(rows) > limit, "total": len(rows)}


class SyncEquipmentSDK:
    def get_status(self, workshop_id: str, device_id: str) -> dict[str, Any] | None:
        return data.status_payload(workshop_id, device_id)

    def get_alarms(self, workshop_id: str, device_id: str, limit: int) -> dict[str, Any]:
        rows = data.alarm_rows(workshop_id, device_id)
        return {"items": rows[:limit], "has_more": len(rows) > limit, "total": len(rows)}

class QueryEquipmentSource:
    """Trusted query source with bound parameters and internal cursor paging."""

    def get_status(self, workshop_id: str, device_id: str) -> dict[str, Any] | None:
        return data.status_payload(workshop_id, device_id)

    def get_alarms_page(
        self,
        workshop_id: str,
        device_id: str,
        cursor: str | None,
        page_size: int,
    ) -> dict[str, Any]:
        return data.alarm_page(workshop_id, device_id, cursor, page_size)
