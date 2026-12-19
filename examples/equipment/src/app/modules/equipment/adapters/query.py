"""Controlled query gateway built from a trusted cursor source and QueryLimits."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from app.extensions import CallRunner, DependencyError, QueryLimits, QueryPage

from ..errors import invalid_response
from ..schemas import AlarmPage, DeviceStatusRecord
from .common import classify_upstream_failure, parse_alarm_records, parse_status


class AlarmQuerySource(Protocol):
    def get_status(self, workshop_id: str, device_id: str) -> object: ...

    def get_alarms_page(
        self, workshop_id: str, device_id: str, cursor: str | None, page_size: int
    ) -> object: ...


class QueryEquipmentGateway:
    def __init__(self, source: AlarmQuerySource, runner: CallRunner, *, page_size: int = 2) -> None:
        if not isinstance(page_size, int) or isinstance(page_size, bool) or page_size < 1:
            raise ValueError("page_size must be a positive integer")
        self._source = source
        self._runner = runner
        self._page_size = page_size

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        await self._runner.finish_with(self._close_now)

    async def _close_now(self) -> None:
        await self._runner.aclose()

    async def get_status(self, workshop_id: str, device_id: str) -> DeviceStatusRecord:
        try:
            payload = await self._runner.run_blocking(
                lambda: self._source.get_status(workshop_id, device_id)
            )
        except DependencyError:
            raise
        except Exception as error:
            raise classify_upstream_failure(error) from None
        return parse_status(payload, workshop_id, device_id)

    def _page(self, payload: object, workshop_id: str, device_id: str) -> QueryPage:
        if not isinstance(payload, Mapping):
            raise invalid_response("上游查询页不是 JSON 对象。")
        has_more = payload.get("has_more")
        if not isinstance(has_more, bool):
            raise invalid_response("上游查询页缺少可确认的 has_more。")
        raw_cursor = payload.get("next_cursor")
        if raw_cursor is not None and not isinstance(raw_cursor, str):
            raise invalid_response("上游查询游标格式无效。")
        raw_total = payload.get("total")
        if raw_total is not None and (
            isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 0
        ):
            raise invalid_response("上游查询总数格式无效。")
        records = parse_alarm_records(payload.get("items"), workshop_id, device_id)
        return QueryPage(
            items=records, has_more=has_more, next_cursor=raw_cursor, total=raw_total
        )

    async def get_alarms(
        self, workshop_id: str, device_id: str, limit: int
    ) -> AlarmPage:
        limits = QueryLimits(max_rows=limit, overflow_mode="truncate")

        async def fetch(cursor: str | None) -> QueryPage:
            try:
                payload = await self._runner.run_blocking(
                    lambda: self._source.get_alarms_page(
                        workshop_id, device_id, cursor, self._page_size
                    )
                )
            except DependencyError:
                raise
            except Exception as error:
                raise classify_upstream_failure(error) from None
            return self._page(payload, workshop_id, device_id)

        window = await limits.collect(fetch)
        return AlarmPage(
            items=window.items, has_more=window.truncated, total=window.total
        )
