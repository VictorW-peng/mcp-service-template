import asyncio
import time
import httpx
import pytest

from app.extensions import (
    CallRunner,
    DependencyError,
    DependencyErrorCode,
    ExecutionPolicy,
    ExecutionState,
    HttpClient,
)
from app.modules.equipment.adapters.async_sdk import AsyncSdkEquipmentGateway
from app.modules.equipment.adapters.http import ALARMS_PATH, STATUS_PATH, HttpEquipmentGateway
from app.modules.equipment.adapters.query import QueryEquipmentGateway
from app.modules.equipment.adapters.sync_sdk import SyncSdkEquipmentGateway
from app.modules.equipment.mock import data as mock_data
from app.modules.equipment.mock.sdk import (
    AsyncEquipmentSDK,
    QueryEquipmentSource,
    SyncEquipmentSDK,
)
from app.modules.equipment.mock.transport import build_mock_transport
from app.modules.equipment.schemas import AlarmRecord, DeviceStatusRecord

SOURCES = ("http", "async_sdk", "sync_sdk", "query")


def make_gateway(source, policy=None):
    policy = policy or ExecutionPolicy()
    if source == "http":
        client = HttpClient(
            "http://equipment.mock", policy=policy, transport=build_mock_transport()
        )
        return HttpEquipmentGateway(client)
    if source == "async_sdk":
        return AsyncSdkEquipmentGateway(
            AsyncEquipmentSDK(), CallRunner(policy, name="equipment.async_sdk")
        )
    if source == "sync_sdk":
        return SyncSdkEquipmentGateway(
            SyncEquipmentSDK(), CallRunner(policy, name="equipment.sync_sdk")
        )
    return QueryEquipmentGateway(QueryEquipmentSource(), CallRunner(policy, name="equipment.query"))


def records(workshop_id="W01", device_id="A08"):
    return tuple(
        AlarmRecord.model_validate(row)
        for row in mock_data.alarm_rows(workshop_id, device_id)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("source", SOURCES)
async def test_all_sources_return_the_same_samples_and_limit_contract(source):
    gateway = make_gateway(source)
    await gateway.start()
    try:
        assert await gateway.get_status("W01", "A08") == DeviceStatusRecord(
            workshop_id="W01", device_id="A08", status="主轴温度异常"
        )
        assert await gateway.get_status("W01", "B09") == DeviceStatusRecord(
            workshop_id="W01", device_id="B09", status="正常运行"
        )
        page = await gateway.get_alarms("W01", "A08", 100)
        assert page.items == records() and page.has_more is False and page.total == 4
        bounded = await gateway.get_alarms("W01", "A08", 2)
        assert len(bounded.items) == 2 and bounded.has_more is True
        assert bounded.total == 4
        assert [item.alarm_code for item in bounded.items] == ["TEMP_001", "TEMP_002"]
        empty = await gateway.get_alarms("W01", "B09", 100)
        assert empty.items == () and empty.has_more is False and empty.total == 0
        exact = await gateway.get_alarms("W01", "A08", 4)
        assert len(exact.items) == 4 and exact.has_more is False and exact.total == 4
    finally:
        await gateway.close()


def wrong_record():
    row = dict(mock_data.alarm_rows("W01", "A08")[0])
    row["device_id"] = "B09"
    return row


@pytest.mark.asyncio
async def test_http_sends_bound_parameters_to_fixed_paths_and_maps_statuses():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={"workshop_id": "W01", "device_id": "A08", "status": "主轴温度异常"},
        )

    client = HttpClient(
        "https://upstream.test/", policy=ExecutionPolicy(), transport=httpx.MockTransport(handler)
    )
    gateway = HttpEquipmentGateway(client)
    await gateway.start()
    try:
        await gateway.get_status("W01", "A08")
    finally:
        await gateway.close()
    request = requests[0]
    assert request.url.path == STATUS_PATH
    assert dict(request.url.params) == {"workshop_id": "W01", "device_id": "A08"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status, expected_code, expected_state",
    [
        (403, DependencyErrorCode.DEPENDENCY_UNAVAILABLE, ExecutionState.UNKNOWN),
        (500, DependencyErrorCode.DEPENDENCY_UNAVAILABLE, ExecutionState.UNKNOWN),
        (302, DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE, ExecutionState.UNKNOWN),
    ],
)
async def test_http_statuses_are_classified_safely(status, expected_code, expected_state):
    client = HttpClient(
        "https://upstream.test/",
        policy=ExecutionPolicy(),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(status, text="secret-upstream-payload")
        ),
    )
    gateway = HttpEquipmentGateway(client)
    await gateway.start()
    try:
        with pytest.raises(DependencyError) as error:
            await gateway.get_status("W01", "A08")
        assert error.value.code is expected_code
        assert error.value.execution_state is expected_state
        assert "secret-upstream-payload" not in str(error.value)
    finally:
        await gateway.close()




@pytest.mark.asyncio
async def test_http_rejection_requires_a_business_protocol_confirmation():
    client = HttpClient(
        "https://upstream.test/",
        policy=ExecutionPolicy(),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(403, json={"outcome": "rejected"})
        ),
    )
    gateway = HttpEquipmentGateway(client)
    await gateway.start()
    try:
        with pytest.raises(DependencyError) as error:
            await gateway.get_status("W01", "A08")
        assert error.value.code is DependencyErrorCode.DEPENDENCY_REJECTED
        assert error.value.execution_state is ExecutionState.REJECTED
    finally:
        await gateway.close()


@pytest.mark.asyncio
async def test_invalid_json_and_missing_fields_are_dependency_response_errors():
    for response in (
        httpx.Response(200, text="{not json"),
        httpx.Response(200, json={"workshop_id": "W01", "device_id": "A08"}),
        httpx.Response(200, json={"workshop_id": "W01", "device_id": "A08", "status": " "}),
    ):
        client = HttpClient(
            "https://upstream.test/",
            policy=ExecutionPolicy(),
            transport=httpx.MockTransport(lambda request, r=response: r),
        )
        gateway = HttpEquipmentGateway(client)
        await gateway.start()
        try:
            with pytest.raises(DependencyError) as error:
                await gateway.get_status("W01", "A08")
            assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE
            assert error.value.execution_state is ExecutionState.UNKNOWN
        finally:
            await gateway.close()


@pytest.mark.asyncio
async def test_http_adapter_counts_an_extra_probe_record_as_truncation():
    rows = mock_data.alarm_rows("W01", "A08")[:3]

    def handler(request):
        assert request.url.path == ALARMS_PATH
        assert request.url.params["limit"] == "3"
        return httpx.Response(200, json={"items": rows, "has_more": False})

    client = HttpClient(
        "https://upstream.test/", policy=ExecutionPolicy(), transport=httpx.MockTransport(handler)
    )
    gateway = HttpEquipmentGateway(client)
    await gateway.start()
    try:
        page = await gateway.get_alarms("W01", "A08", 2)
        assert len(page.items) == 2 and page.has_more is True
    finally:
        await gateway.close()


class WrongAsyncSdk:
    async def get_status(self, workshop_id, device_id):
        raise AssertionError("not used")

    async def get_alarms(self, workshop_id, device_id, limit):
        return {"items": [wrong_record()], "has_more": False}


class WrongSyncSdk:
    def get_status(self, workshop_id, device_id):
        raise AssertionError("not used")

    def get_alarms(self, workshop_id, device_id, limit):
        return {"items": [wrong_record()], "has_more": False}


class WrongQuerySource:
    def get_status(self, workshop_id, device_id):
        raise AssertionError("not used")

    def get_alarms_page(self, workshop_id, device_id, cursor, page_size):
        return {"items": [wrong_record()], "has_more": False, "next_cursor": None}


@pytest.mark.asyncio
async def test_each_adapter_rejects_a_cross_device_record():
    policy = ExecutionPolicy()
    http_client = HttpClient(
        "https://upstream.test/",
        policy=policy,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"items": [wrong_record()], "has_more": False}
            )
        ),
    )
    gateways = [
        HttpEquipmentGateway(http_client),
        AsyncSdkEquipmentGateway(WrongAsyncSdk(), CallRunner(policy, "wrong-async")),
        SyncSdkEquipmentGateway(WrongSyncSdk(), CallRunner(policy, "wrong-sync")),
        QueryEquipmentGateway(WrongQuerySource(), CallRunner(policy, "wrong-query")),
    ]
    try:
        for gateway in gateways:
            await gateway.start()
            with pytest.raises(DependencyError) as error:
                await gateway.get_alarms("W01", "A08", 100)
            assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE
            assert error.value.execution_state is ExecutionState.UNKNOWN
    finally:
        for gateway in gateways:
            await gateway.close()


class LoopingQuerySource:
    def __init__(self):
        self.calls = 0

    def get_status(self, workshop_id, device_id):
        return mock_data.status_payload(workshop_id, device_id)

    def get_alarms_page(self, workshop_id, device_id, cursor, page_size):
        self.calls += 1
        return {
            "items": [mock_data.alarm_rows(workshop_id, device_id)[0]],
            "has_more": True,
            "next_cursor": "same",
        }


@pytest.mark.asyncio
async def test_query_rejects_a_repeated_cursor_and_never_claims_completeness():
    gateway = QueryEquipmentGateway(LoopingQuerySource(), CallRunner(ExecutionPolicy(), "loop"))
    with pytest.raises(DependencyError) as error:
        await gateway.get_alarms("W01", "A08", 100)
    assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE


class FailingSecondPage:
    def __init__(self):
        self.calls = 0

    def get_status(self, workshop_id, device_id):
        return mock_data.status_payload(workshop_id, device_id)

    def get_alarms_page(self, workshop_id, device_id, cursor, page_size):
        self.calls += 1
        if cursor is None:
            return {
                "items": mock_data.alarm_rows(workshop_id, device_id)[:1],
                "has_more": True,
                "next_cursor": "next",
            }
        raise RuntimeError("private-upstream-detail")


@pytest.mark.asyncio
async def test_query_mid_page_failure_is_a_safe_dependency_error():
    gateway = QueryEquipmentGateway(FailingSecondPage(), CallRunner(ExecutionPolicy(), "failing"))
    with pytest.raises(DependencyError) as error:
        await gateway.get_alarms("W01", "A08", 100)
    assert error.value.code is DependencyErrorCode.DEPENDENCY_UNAVAILABLE
    assert error.value.execution_state is ExecutionState.UNKNOWN
    assert "private" not in str(error.value)


@pytest.mark.asyncio
async def test_query_stops_reading_when_the_limit_is_reached():
    source = LoopingQuerySource()
    gateway = QueryEquipmentGateway(source, CallRunner(ExecutionPolicy(), "bounded"))
    page = await gateway.get_alarms("W01", "A08", 1)
    assert len(page.items) == 1 and page.has_more is True
    assert source.calls == 1


class SlowSyncQuerySource:
    def get_status(self, workshop_id, device_id):
        time.sleep(0.15)
        return mock_data.status_payload(workshop_id, device_id)

    def get_alarms_page(self, workshop_id, device_id, cursor, page_size):
        return {"items": [], "has_more": False}


@pytest.mark.asyncio
async def test_query_source_runs_in_the_blocking_executor_not_the_event_loop():
    gateway = QueryEquipmentGateway(SlowSyncQuerySource(), CallRunner(ExecutionPolicy(), "slow-query"))

    async def heartbeat():
        await asyncio.sleep(0.01)
        return "beat"

    task = asyncio.create_task(gateway.get_status("W01", "A08"))
    assert await asyncio.wait_for(heartbeat(), 0.05) == "beat"
    assert not task.done()
    assert (await task).status == "主轴温度异常"
