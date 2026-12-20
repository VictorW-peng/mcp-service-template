import asyncio

import pytest

from app.core.execution.runner import CallRunner, current_deadline
from app.core.request_context import result_call
from app.extensions import (
    DependencyError,
    DependencyErrorCode,
    ExecutionPolicy,
    ExecutionState,
    QueryLimits,
)
from app.modules.equipment.mock import data as mock_data
from app.modules.equipment.schemas import (
    AlarmPage,
    AlarmRecord,
    AlarmResult,
    DeviceStatusRecord,
)
from app.modules.equipment.service import EquipmentService


def records(workshop_id="W01", device_id="A08", count=None):
    values = tuple(
        AlarmRecord.model_validate(row)
        for row in mock_data.alarm_rows(workshop_id, device_id)
    )
    return values if count is None else values[:count]


class FakeGateway:
    def __init__(self, status=None, page=None):
        self.status = status if status is not None else DeviceStatusRecord(
            workshop_id="W01", device_id="A08", status="主轴温度异常"
        )
        self.page = page if page is not None else AlarmPage(items=records(), has_more=False)
        self.status_calls = []
        self.alarm_calls = []

    async def get_status(self, workshop_id, device_id):
        self.status_calls.append((workshop_id, device_id))
        return self.status

    async def get_alarms(self, workshop_id, device_id, limit):
        self.alarm_calls.append((workshop_id, device_id, limit))
        return self.page


@pytest.mark.asyncio
async def test_allowed_device_returns_same_identity_and_public_alarm_fields():
    gateway = FakeGateway()
    service = EquipmentService(lambda: gateway, QueryLimits(100, "truncate"))
    with result_call("service-request-1"):
        result = await service.get_status("W01", "A08")
    assert result.workshop_id == "W01"
    assert result.device_id == "A08"
    assert result.status == "主轴温度异常"
    assert result.result_meta.request_id == "service-request-1"
    assert [source.code for source in result.result_meta.sources] == ["equipment_mock"]
    assert gateway.status_calls == [("W01", "A08")]

    with result_call("service-request-2"):
        alarms = await service.get_alarms(" W01 ", " A08 ")
    assert alarms.count == 4 and alarms.total == 4 and alarms.truncated is False
    assert alarms.truncation_reason is None
    assert alarms.result_meta.request_id == "service-request-2"
    assert [alarm.alarm_code for alarm in alarms.items] == [
        "TEMP_001",
        "TEMP_002",
        "TEMP_003",
        "TEMP_001",
    ]
    assert gateway.alarm_calls == [("W01", "A08", 100)]
    assert set(alarms.items[0].model_dump()) == {
        "alarm_ref",
        "alarm_code",
        "level",
        "message",
        "occurred_at",
    }
    assert alarms.items[0].occurred_at.utcoffset().total_seconds() == 8 * 3600


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "workshop_id, device_id",
    [("W02", "A08"), ("W01", "A09"), ("", "A08"), ("  ", "A08"), ("W01", "  ")],
)
async def test_scope_is_denied_before_acquiring_the_gateway(workshop_id, device_id):
    calls = []

    def provider():
        calls.append("provider")
        return FakeGateway()

    service = EquipmentService(provider, QueryLimits(100, "truncate"))
    with pytest.raises(DependencyError) as error:
        await service.get_status(workshop_id, device_id)
    assert error.value.code is DependencyErrorCode.QUERY_SCOPE_DENIED
    assert error.value.execution_state is ExecutionState.NOT_SENT
    assert calls == []


@pytest.mark.asyncio
async def test_status_response_must_match_the_request_and_be_nonempty():
    for wrong in (
        DeviceStatusRecord(workshop_id="W01", device_id="B09", status="x"),
        {"workshop_id": "W01", "device_id": "A08", "status": " "},
        {"workshop_id": "W01", "device_id": "A08"},
    ):
        gateway = FakeGateway(status=wrong)
        service = EquipmentService(lambda: gateway, QueryLimits(100, "truncate"))
        with pytest.raises(DependencyError) as error:
            await service.get_status("W01", "A08")
        assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE
        assert error.value.execution_state is ExecutionState.UNKNOWN


@pytest.mark.asyncio
async def test_alarm_record_owned_by_another_device_rejects_the_whole_result():
    good = records("W01", "A08", 1)[0].model_copy(update={"device_id": "B09"})
    page = AlarmPage(items=(good,), has_more=False)
    service = EquipmentService(lambda: FakeGateway(page=page), QueryLimits(100, "truncate"))
    with pytest.raises(DependencyError) as error:
        await service.get_alarms("W01", "A08")
    assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE
    assert error.value.execution_state is ExecutionState.UNKNOWN


@pytest.mark.asyncio
async def test_truncate_and_reject_follow_the_shared_query_limits():
    page = AlarmPage(items=records(count=2), has_more=True)
    gateway = FakeGateway(page=page)
    truncating = EquipmentService(lambda: gateway, QueryLimits(2, "truncate"))
    with result_call("service-request-3"):
        result = await truncating.get_alarms("W01", "A08")
    assert isinstance(result, AlarmResult)
    assert result.count == 2 and result.truncated is True and len(result.items) == 2
    assert result.total is None
    assert result.truncation_reason.value == "row_limit"

    rejecting = EquipmentService(lambda: gateway, QueryLimits(2, "reject"))
    with pytest.raises(DependencyError) as error:
        await rejecting.get_alarms("W01", "A08")
    assert error.value.code is DependencyErrorCode.QUERY_LIMIT_EXCEEDED
    assert error.value.execution_state is ExecutionState.COMPLETED


@pytest.mark.asyncio
async def test_exactly_max_without_more_is_not_truncated_and_b09_is_empty():
    exact = FakeGateway(page=AlarmPage(items=records(count=2), has_more=False))
    service = EquipmentService(lambda: exact, QueryLimits(2, "truncate"))
    with result_call("service-request-4"):
        result = await service.get_alarms("W01", "A08")
    assert result.count == 2 and result.total == 2 and result.truncated is False
    empty_gateway = FakeGateway(page=AlarmPage(items=(), has_more=False))
    with result_call("service-request-5"):
        empty = await EquipmentService(
            lambda: empty_gateway, QueryLimits(2, "truncate")
        ).get_alarms("W01", "B09")
    assert empty.count == 0 and empty.total == 0 and empty.items == []
    assert empty.truncated is False and empty.truncation_reason is None


@pytest.mark.asyncio
async def test_a_has_more_page_without_records_is_an_invalid_response():
    page = AlarmPage(items=(), has_more=True)
    service = EquipmentService(lambda: FakeGateway(page=page), QueryLimits(2, "truncate"))
    with pytest.raises(DependencyError) as error:
        await service.get_alarms("W01", "A08")
    assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE


@pytest.mark.asyncio
async def test_budget_runner_supplies_one_deadline_for_the_whole_gateway_call():
    seen = []

    class DeadlineGateway(FakeGateway):
        async def get_status(self, workshop_id, device_id):
            seen.append(current_deadline())
            await asyncio.sleep(0)
            seen.append(current_deadline())
            return await super().get_status(workshop_id, device_id)

    runner = CallRunner(ExecutionPolicy(timeout_seconds=5), "equipment.call")
    service = EquipmentService(
        lambda: DeadlineGateway(), QueryLimits(100, "truncate"), budget_runner=runner
    )
    assert current_deadline() is None
    with result_call("service-request-6"):
        await service.get_status("W01", "A08")
    assert seen[0] is not None and seen[0] == seen[1]
    assert current_deadline() is None


@pytest.mark.asyncio
async def test_trusted_total_survives_row_truncation():
    page = AlarmPage(items=records(), has_more=False, total=4)
    service = EquipmentService(lambda: FakeGateway(page=page), QueryLimits(2, "truncate"))
    with result_call("service-request-7"):
        result = await service.get_alarms("W01", "A08")
    assert result.count == 2 and result.total == 4
    assert result.truncated is True and result.truncation_reason.value == "row_limit"


@pytest.mark.asyncio
async def test_conflicting_total_evidence_is_rejected():
    for page in (
        AlarmPage(items=records(), has_more=False, total=3),
        AlarmPage(items=records(count=2), has_more=True, total=2),
        AlarmPage(items=records(), has_more=False, total=5),
    ):
        service = EquipmentService(lambda page=page: FakeGateway(page=page), QueryLimits(100, "truncate"))
        with pytest.raises(DependencyError) as error:
            await service.get_alarms("W01", "A08")
        assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE


@pytest.mark.asyncio
async def test_data_time_is_used_only_as_trusted_business_time():
    from datetime import datetime, timezone

    page = AlarmPage(
        items=records(count=1),
        has_more=False,
        total=1,
        data_time=datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc),
    )
    service = EquipmentService(lambda: FakeGateway(page=page), QueryLimits(100, "truncate"))
    with result_call("service-request-8"):
        result = await service.get_alarms("W01", "A08")
    assert result.result_meta.data_time == page.data_time


@pytest.mark.asyncio
async def test_authorized_scope_denial_is_decided_before_acquiring_the_gateway(monkeypatch):
    from app.modules.equipment import service as equipment_service

    monkeypatch.setattr(
        equipment_service, "ALLOWED_DEVICES", frozenset({("W01", "B09")})
    )
    calls = []

    def provider():
        calls.append("provider")
        return FakeGateway()

    service = EquipmentService(provider, QueryLimits(100, "truncate"))
    with pytest.raises(DependencyError) as error:
        await service.get_alarms("W01", "A08")
    assert error.value.code is DependencyErrorCode.QUERY_SCOPE_DENIED
    assert error.value.execution_state is ExecutionState.NOT_SENT
    assert calls == []
