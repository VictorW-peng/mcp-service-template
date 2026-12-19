"""One fixed equipment dataset shared by all four adapters."""

from datetime import datetime
import json
from typing import Any


STATUS_BY_DEVICE = {
    ("W01", "A08"): "主轴温度异常",
    ("W01", "B09"): "正常运行",
}

ALARMS = (
    {
        "alarm_id": "A08-001",
        "workshop_id": "W01",
        "device_id": "A08",
        "alarm_code": "TEMP_001",
        "level": "high",
        "message": "主轴温度超过设定阈值",
        "occurred_at": "2026-12-18T09:30:00+08:00",
    },
    {
        "alarm_id": "A08-002",
        "workshop_id": "W01",
        "device_id": "A08",
        "alarm_code": "TEMP_002",
        "level": "medium",
        "message": "冷却液流量低于预警值",
        "occurred_at": "2026-12-18T09:20:00+08:00",
    },
    {
        "alarm_id": "A08-003",
        "workshop_id": "W01",
        "device_id": "A08",
        "alarm_code": "TEMP_003",
        "level": "medium",
        "message": "主轴振动幅度偏大",
        "occurred_at": "2026-12-18T09:15:00+08:00",
    },
    {
        "alarm_id": "A08-004",
        "workshop_id": "W01",
        "device_id": "A08",
        "alarm_code": "TEMP_004",
        "level": "low",
        "message": "环境散热效率下降",
        "occurred_at": "2026-12-18T09:00:00+08:00",
    },
)


def status_payload(workshop_id: str, device_id: str) -> dict[str, Any] | None:
    status = STATUS_BY_DEVICE.get((workshop_id, device_id))
    if status is None:
        return None
    return {
        "workshop_id": workshop_id,
        "device_id": device_id,
        "status": status,
    }


def alarm_rows(workshop_id: str, device_id: str) -> list[dict[str, Any]]:
    rows = [
        dict(row)
        for row in ALARMS
        if row["workshop_id"] == workshop_id and row["device_id"] == device_id
    ]
    return sorted(
        rows,
        key=lambda row: (-datetime.fromisoformat(row["occurred_at"]).timestamp(), row["alarm_id"]),
    )


def alarm_page(
    workshop_id: str, device_id: str, cursor: str | None, page_size: int
) -> dict[str, Any]:
    if not isinstance(page_size, int) or isinstance(page_size, bool) or page_size < 1:
        raise ValueError("page_size must be a positive integer")
    rows = alarm_rows(workshop_id, device_id)
    offset = 0 if cursor is None else int(cursor)
    if offset < 0 or offset > len(rows):
        raise ValueError("invalid cursor")
    page = rows[offset : offset + page_size]
    end = offset + len(page)
    has_more = end < len(rows)
    return {
        "items": page,
        "has_more": has_more,
        "next_cursor": str(end) if has_more else None,
        "total": len(rows),
    }


def json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")
