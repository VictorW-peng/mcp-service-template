"""HTTP gateway: fixed paths, bound parameters and a managed HttpClient."""

from __future__ import annotations

import httpx

from app.extensions import DependencyError, DependencyErrorCode, ExecutionState, HttpClient

from ..errors import invalid_response
from ..schemas import AlarmPage, DeviceStatusRecord
from .common import alarm_page_from_payload, parse_status

STATUS_PATH = "/api/equipment/status"
ALARMS_PATH = "/api/equipment/alarms"


def _check_status(response: httpx.Response) -> None:
    code = response.status_code
    if 200 <= code < 300:
        return
    if 300 <= code < 400:
        raise invalid_response("上游返回了未预期的重定向或状态码。")
    # HTTP status alone never proves whether an operation ran. A rejection must
    # be confirmed by the adapter's business protocol (`outcome: rejected`).
    rejection = False
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict) and (
        payload.get("outcome") == "rejected" or payload.get("rejected") is True
    ):
        rejection = True
    if rejection:
        raise DependencyError(
            DependencyErrorCode.DEPENDENCY_REJECTED,
            ExecutionState.REJECTED,
            "上游业务协议明确拒绝了本次查询。",
        )
    if code >= 400:
        raise DependencyError(
            DependencyErrorCode.DEPENDENCY_UNAVAILABLE,
            ExecutionState.UNKNOWN,
            f"上游返回错误状态 HTTP {code}，无法确认上游执行结果。",
        )
    raise invalid_response("上游返回了未预期的状态码。")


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

    async def get_status(self, workshop_id: str, device_id: str) -> DeviceStatusRecord:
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
