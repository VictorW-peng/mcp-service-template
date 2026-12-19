import asyncio

import pytest

from app.core.execution.runner import CallRunner, current_deadline
from app.extensions import (DependencyError, DependencyErrorCode, ExecutionPolicy, ExecutionState,
    QueryLimits,)
from app.modules.equipment.mock import data as mock_data
from app.modules.equipment.schemas import (AlarmPage, AlarmRecord, AlarmResult, DeviceStatus)
from app.modules.equipment.service import EquipmentService


def records(workshop_id="W01", device_id="A08", count=None):
    values = tuple(
        AlarmRecord.model_validate(row)
        for row in mock_data.alarm_rows(workshop_id, device_id)
    )
    return values if count is None else values[:count]


class FakeGateway:
    def __init__(self, status=None, page=None):
        self.status = status if status is not None else DeviceStatus(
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
    result = await service.get_status("W01", "A08")
    assert result == DeviceStatus(
        workshop_id="W01", device_id="A08", status="主轴温度异常"
    )
    assert gateway.status_calls == [("W01", "A08")]

    alarms = await service.get_alarms(" W01 ", " A08 ")
    assert alarms.count == 4 and alarms.truncated is False
    assert [alarm.alarm_code for alarm in alarms.items] == [
        "TEMP_001",
        "TEMP_002",
        "TEMP_003",
        "TEMP_004",
    ]
    assert gateway.alarm_calls == [("W01", "A08", 100)]
    assert set(alarms.items[0].model_dump()) == {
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
        DeviceStatus(workshop_id="W01", device_id="B09", status="x"),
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
    result = await truncating.get_alarms("W01", "A08")
    assert isinstance(result, AlarmResult)
    assert result.count == 2 and result.truncated is True and len(result.items) == 2

    rejecting = EquipmentService(lambda: gateway, QueryLimits(2, "reject"))
    with pytest.raises(DependencyError) as error:
        await rejecting.get_alarms("W01", "A08")
    assert error.value.code is DependencyErrorCode.QUERY_LIMIT_EXCEEDED
    assert error.value.execution_state is ExecutionState.COMPLETED


@pytest.mark.asyncio
async def test_exactly_max_without_more_is_not_truncated_and_b09_is_empty():
    exact = FakeGateway(page=AlarmPage(items=records(count=2), has_more=False))
    service = EquipmentService(lambda: exact, QueryLimits(2, "truncate"))
    result = await service.get_alarms("W01", "A08")
    assert result.count == 2 and result.truncated is False
    empty_gateway = FakeGateway(page=AlarmPage(items=(), has_more=False))
    empty = await EquipmentService(lambda: empty_gateway, QueryLimits(2, "truncate")).get_alarms(
        "W01", "B09"
    )
    assert empty.count == 0 and empty.items == [] and empty.truncated is False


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
    service = EquipmentService(lambda: DeadlineGateway(), QueryLimits(100, "truncate"), budget_runner=runner)
    assert current_deadline() is None
    await service.get_status("W01", "A08")
    assert seen[0] is not None and seen[0] == seen[1]
    assert current_deadline() is None
