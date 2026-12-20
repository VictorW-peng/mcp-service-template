"""Equipment business rules independent of the selected data source."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime

from pydantic import ValidationError

from app.extensions import (
    CallRunner,
    QueryLimits,
    ResultSource,
    TruncationReason,
    build_result_meta,
)

from .errors import invalid_response, scope_denied
from .gateway import EquipmentGateway
from .schemas import (
    Alarm,
    AlarmPage,
    AlarmResult,
    DeviceRef,
    DeviceStatus,
    DeviceStatusRecord,
)

ALLOWED_DEVICES = frozenset({("W01", "A08"), ("W01", "B09")})
MOCK_RESULT_SOURCE = ResultSource(code="equipment_mock", name="设备监控模拟系统")
HTTP_RESULT_SOURCE = ResultSource(code="equipment_http", name="设备监控系统")


class EquipmentService:
    """Validate scope and ownership, then apply the shared query limit."""

    def __init__(
        self,
        gateway_provider: Callable[[], EquipmentGateway],
        limits: QueryLimits,
        *,
        budget_runner: CallRunner | None = None,
        check_access: Callable[[], None] | None = None,
        result_source: ResultSource = MOCK_RESULT_SOURCE,
    ) -> None:
        self._gateway_provider = gateway_provider
        self._check_access = check_access
        self._limits = limits
        self._budget_runner = budget_runner
        self._result_source = result_source

    def _reference(self, workshop_id: str, device_id: str) -> DeviceRef:
        try:
            reference = DeviceRef(workshop_id=workshop_id, device_id=device_id)
        except ValidationError:
            raise scope_denied() from None
        if (reference.workshop_id, reference.device_id) not in ALLOWED_DEVICES:
            raise scope_denied()
        if self._check_access:
            self._check_access()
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
        record = self._checked_status(value, reference)
        meta = build_result_meta(
            sources=[self._result_source], data_time=record.data_time
        )
        return DeviceStatus(
            workshop_id=reference.workshop_id,
            device_id=reference.device_id,
            status=record.status,
            result_meta=meta,
        )

    @staticmethod
    def _checked_status(value: object, reference: DeviceRef) -> DeviceStatusRecord:
        try:
            record = DeviceStatusRecord.model_validate(value)
        except ValidationError:
            raise invalid_response("上游状态响应不符合设备接口约定。") from None
        if (
            record.workshop_id != reference.workshop_id
            or record.device_id != reference.device_id
        ):
            raise invalid_response("上游状态记录不属于请求设备。")
        text = record.status.strip()
        if not text:
            raise invalid_response("上游返回了空状态。")
        return record.model_copy(
            update={
                "workshop_id": reference.workshop_id,
                "device_id": reference.device_id,
                "status": text,
            }
        )

    async def get_alarms(self, workshop_id: str, device_id: str) -> AlarmResult:
        reference = self._reference(workshop_id, device_id)
        async with self._budget():
            gateway = self._gateway_provider()
            raw_page = await gateway.get_alarms(
                reference.workshop_id, reference.device_id, self._limits.max_rows
            )
        page = self._checked_page(raw_page, reference)
        public_items: tuple[Alarm, ...] = tuple(
            record.public_alarm() for record in page.items
        )

        if page.total is not None:
            trusted_total: int | None = page.total
        elif page.has_more:
            trusted_total = None
        else:
            trusted_total = len(public_items)

        window = self._limits.select(public_items, has_more=page.has_more)
        if window.truncated:
            total = trusted_total
            if total is not None and total <= len(window.items):
                raise invalid_response("上游总数与部分结果不一致。")
        else:
            total = len(window.items)

        meta = build_result_meta(
            sources=[self._result_source], data_time=page.data_time
        )
        return AlarmResult(
            items=list(window.items),
            count=len(window.items),
            total=total,
            truncated=window.truncated,
            truncation_reason=(
                TruncationReason.ROW_LIMIT if window.truncated else None
            ),
            result_meta=meta,
        )

    @staticmethod
    def _checked_page(page: object, reference: DeviceRef) -> AlarmPage:
        try:
            parsed = AlarmPage.model_validate(page)
        except ValidationError:
            raise invalid_response("上游告警分页不符合设备接口约定。") from None
        if parsed.has_more and not parsed.items:
            raise invalid_response("上游告警分页无法确认完整性。")
        if parsed.total is not None:
            if parsed.total < len(parsed.items):
                raise invalid_response("上游告警总数与记录数不一致。")
            if not parsed.has_more and parsed.total != len(parsed.items):
                raise invalid_response("上游告警总数与完整列表不一致。")
            if parsed.has_more and parsed.total <= len(parsed.items):
                raise invalid_response("上游告警总数与分页证据不一致。")
        seen_refs = set()
        seen_ids: set[str] = set()
        for record in parsed.items:
            if (
                record.workshop_id != reference.workshop_id
                or record.device_id != reference.device_id
            ):
                raise invalid_response("上游告警记录不属于请求设备。")
            if record.alarm_id in seen_ids or record.alarm_ref in seen_refs:
                raise invalid_response("上游告警记录存在重复的唯一键。")
            seen_refs.add(record.alarm_ref)
            seen_ids.add(record.alarm_id)
        ordered = sorted(
            parsed.items,
            key=lambda record: (-_timestamp(record.occurred_at), record.alarm_id),
        )
        return parsed.model_copy(update={"items": tuple(ordered)})


def _timestamp(value: datetime) -> float:
    return value.timestamp()
