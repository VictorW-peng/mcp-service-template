"""Equipment business rules independent of the selected data source."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime

from pydantic import ValidationError

from app.extensions import CallRunner, QueryLimits

from .errors import invalid_response, scope_denied
from .gateway import EquipmentGateway
from .schemas import AlarmPage, AlarmRecord, AlarmResult, DeviceRef, DeviceStatus

ALLOWED_DEVICES = frozenset({("W01", "A08"), ("W01", "B09")})


class EquipmentService:
    """Validate scope and ownership, then apply the shared query limit."""

    def __init__(
        self,
        gateway_provider: Callable[[], EquipmentGateway],
        limits: QueryLimits,
        *,
        budget_runner: CallRunner | None = None,
    ) -> None:
        self._gateway_provider = gateway_provider
        self._limits = limits
        self._budget_runner = budget_runner

    def _reference(self, workshop_id: str, device_id: str) -> DeviceRef:
        try:
            reference = DeviceRef(workshop_id=workshop_id, device_id=device_id)
        except ValidationError:
            raise scope_denied() from None
        if (reference.workshop_id, reference.device_id) not in ALLOWED_DEVICES:
            raise scope_denied()
        return reference

    @asynccontextmanager
    async def _budget(self):
        if self._budget_runner is None:
            yield
        else:
            async with self._budget_runner.budget():
                yield

    async def get_status(self, workshop_id: str, device_id: str) -> DeviceStatus:
        reference = self._reference(workshop_id, device_id)
        async with self._budget():
            gateway = self._gateway_provider()
            value = await gateway.get_status(reference.workshop_id, reference.device_id)
        return self._checked_status(value, reference)

    @staticmethod
    def _checked_status(value: object, reference: DeviceRef) -> DeviceStatus:
        try:
            status = DeviceStatus.model_validate(value)
        except ValidationError:
            raise invalid_response("上游状态响应不符合设备接口约定。") from None
        if (
            status.workshop_id != reference.workshop_id
            or status.device_id != reference.device_id
        ):
            raise invalid_response("上游状态记录不属于请求设备。")
        text = status.status.strip()
        if not text:
            raise invalid_response("上游返回了空状态。")
        return DeviceStatus(
            workshop_id=reference.workshop_id, device_id=reference.device_id, status=text
        )

    async def get_alarms(self, workshop_id: str, device_id: str) -> AlarmResult:
        reference = self._reference(workshop_id, device_id)
        async with self._budget():
            gateway = self._gateway_provider()
            page = await gateway.get_alarms(
                reference.workshop_id, reference.device_id, self._limits.max_rows
            )
        records, has_more = self._checked_records(page, reference)
        window = self._limits.select(
            [record.public_alarm() for record in records], has_more=has_more
        )
        return AlarmResult(
            items=list(window.items), count=len(window.items), truncated=window.truncated
        )

    @staticmethod
    def _checked_records(
        page: object, reference: DeviceRef
    ) -> tuple[list[AlarmRecord], bool]:
        try:
            parsed = AlarmPage.model_validate(page)
        except ValidationError:
            raise invalid_response("上游告警分页不符合设备接口约定。") from None
        if parsed.has_more and not parsed.items:
            raise invalid_response("上游告警分页无法确认完整性。")
        seen_ids: set[str] = set()
        for record in parsed.items:
            if (
                record.workshop_id != reference.workshop_id
                or record.device_id != reference.device_id
            ):
                raise invalid_response("上游告警记录不属于请求设备。")
            if record.alarm_id in seen_ids:
                raise invalid_response("上游告警记录存在重复的唯一键。")
            seen_ids.add(record.alarm_id)
        ordered = sorted(
            parsed.items,
            key=lambda record: (-_timestamp(record.occurred_at), record.alarm_id),
        )
        return ordered, parsed.has_more


def _timestamp(value: datetime) -> float:
    return value.timestamp()
