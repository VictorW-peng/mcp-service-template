"""HTTP gateway: fixed paths, bound parameters and a managed HttpClient."""

from __future__ import annotations

import httpx

from app.extensions import DependencyError, DependencyErrorCode, ExecutionState, HttpClient

from ..errors import invalid_response
from ..schemas import AlarmPage, DeviceStatus
from .common import alarm_page_from_payload, parse_status

STATUS_PATH = "/api/equipment/status"
ALARMS_PATH = "/api/equipment/alarms"


def _check_status(response: httpx.Response) -> None:
    code = response.status_code
    if 200 <= code < 300:
        return
    if 400 <= code < 500 and code not in (408, 429):
        raise DependencyError(
            DependencyErrorCode.DEPENDENCY_REJECTED,
            ExecutionState.REJECTED,
            f"上游明确拒绝了本次查询（HTTP {code}）。",
        )
    if code >= 500 or code in (408, 429):
        raise DependencyError(
            DependencyErrorCode.DEPENDENCY_UNAVAILABLE,
            ExecutionState.UNKNOWN,
            "上游服务暂时不可用，无法确认上游执行结果。",
        )
    raise invalid_response("上游返回了未预期的重定向或状态码。")


def _json(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError:
        raise invalid_response("上游响应不是合法 JSON。") from None


class HttpEquipmentGateway:
    def __init__(self, client: HttpClient) -> None:
        self._client = client

    async def start(self) -> None:
        await self._client.start()

    async def close(self) -> None:
        await self._client.close()

    async def get_status(self, workshop_id: str, device_id: str) -> DeviceStatus:
        response = await self._client.get(
            STATUS_PATH,
            params={"workshop_id": workshop_id, "device_id": device_id},
        )
        _check_status(response)
        return parse_status(_json(response), workshop_id, device_id)

    async def get_alarms(
        self, workshop_id: str, device_id: str, limit: int
    ) -> AlarmPage:
        response = await self._client.get(
            ALARMS_PATH,
            params={
                "workshop_id": workshop_id,
                "device_id": device_id,
                "limit": limit + 1,
            },
        )
        _check_status(response)
        return alarm_page_from_payload(_json(response), workshop_id, device_id, limit)
