"""Validation shared by the adapters before data crosses the tool boundary."""

from collections.abc import Mapping

from pydantic import ValidationError

from app.extensions import DependencyError, DependencyErrorCode, ExecutionState

from ..errors import invalid_response
from ..schemas import AlarmPage, AlarmRecord, DeviceStatusRecord


def parse_status(payload: object, workshop_id: str, device_id: str) -> DeviceStatusRecord:
    if not isinstance(payload, Mapping):
        raise invalid_response("上游状态响应不是 JSON 对象。")
    try:
        record = DeviceStatusRecord.model_validate(payload)
    except ValidationError:
        raise invalid_response("上游状态响应不符合设备接口约定。") from None
    if record.workshop_id != workshop_id or record.device_id != device_id:
        raise invalid_response("上游状态记录不属于请求设备。")
    text = record.status.strip()
    if not text:
        raise invalid_response("上游返回了空状态。")
    return record.model_copy(
        update={"workshop_id": workshop_id, "device_id": device_id, "status": text}
    )


def _sort_key(record: AlarmRecord) -> tuple[float, str]:
    return (-record.occurred_at.timestamp(), record.alarm_id)


def parse_alarm_records(
    raw_items: object, workshop_id: str, device_id: str
) -> tuple[AlarmRecord, ...]:
    if not isinstance(raw_items, (list, tuple)):
        raise invalid_response("上游告警列表格式无效。")
    records: list[AlarmRecord] = []
    seen_ids: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, Mapping):
            raise invalid_response("上游告警记录不是 JSON 对象。")
        try:
            record = AlarmRecord.model_validate(raw)
        except ValidationError:
            raise invalid_response("上游告警记录不符合设备接口约定。") from None
        if record.workshop_id != workshop_id or record.device_id != device_id:
            raise invalid_response("上游告警记录不属于请求设备。")
        if record.alarm_id in seen_ids:
            raise invalid_response("上游告警记录存在重复的唯一键。")
        seen_ids.add(record.alarm_id)
        records.append(record)
    records.sort(key=_sort_key)
    return tuple(records)


def alarm_page_from_payload(
    payload: object, workshop_id: str, device_id: str, limit: int
) -> AlarmPage:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    if not isinstance(payload, Mapping):
        raise invalid_response("上游告警响应不是 JSON 对象。")
    if "items" not in payload:
        raise invalid_response("上游告警响应缺少 items。")
    records = parse_alarm_records(payload["items"], workshop_id, device_id)
    raw_more = payload.get("has_more")
    if not isinstance(raw_more, bool):
        raise invalid_response("上游告警响应缺少可确认的 has_more。")
    raw_total = payload.get("total")
    total: int | None
    if raw_total is None:
        total = None
    elif isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 0:
        raise invalid_response("上游告警总数格式无效。")
    else:
        total = raw_total
    if total is not None:
        if total < len(records):
            raise invalid_response("上游告警总数与记录数不一致。")
        if not raw_more and total != len(records):
            raise invalid_response("上游告警总数与完整列表不一致。")
        if raw_more and total <= len(records):
            raise invalid_response("上游告警总数与分页证据不一致。")

    has_more = bool(raw_more) or len(records) > limit
    items = records[:limit]
    if has_more and not items:
        raise invalid_response("上游分页声称还有数据但没有可交付记录。")
    try:
        page = AlarmPage(
            items=items,
            has_more=has_more,
            total=total,
            data_time=payload.get("data_time"),
        )
    except ValidationError:
        raise invalid_response("上游告警分页不符合设备接口约定。") from None
    return page


def invalid_query_limit_error() -> DependencyError:
    return DependencyError(
        DependencyErrorCode.QUERY_LIMIT_EXCEEDED,
        ExecutionState.COMPLETED,
        "查询结果超出允许的条数上限。",
    )


def classify_upstream_failure(error: BaseException) -> DependencyError:
    """Translate an SDK/query exception into a safe dependency classification."""
    if isinstance(error, DependencyError):
        return error
    if isinstance(error, TimeoutError):
        return DependencyError(
            DependencyErrorCode.DEPENDENCY_TIMEOUT,
            ExecutionState.UNKNOWN,
            "依赖调用超时，无法确认上游执行结果。",
        )
    return DependencyError(
        DependencyErrorCode.DEPENDENCY_UNAVAILABLE,
        ExecutionState.UNKNOWN,
        "依赖调用失败，无法确认上游执行结果。",
    )
