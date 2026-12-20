
from datetime import datetime
import asyncio

import pytest
from pydantic import BaseModel, ConfigDict, Field

from app.core import request_context
from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.query import QueryLimits
from app.core.results.errors import BusinessError, PublicErrorCode, ToolFailure
from app.core.results.models import (
    ListResult,
    PageInfo,
    ResultMeta,
    ResultSource,
    TruncationReason,
    build_result_meta,
)
from app.core.results.output import OutputContext, OutputPolicy
from app.core.results.policy import ResultPolicy, ToolResultPolicy
from app.core.results.processor import bind_result_call, build_result_processor


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(description="name")
    note: str | None = Field(default=None, description="optional")


class Items(ListResult[Item]):
    pass


class Single(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str
    result_meta: ResultMeta


def make_meta(sources=None):
    return build_result_meta(
        sources=sources or [ResultSource(code="test", name="测试系统")],
        data_time=None,
        source_ref=None,
    )


def single(value: str) -> Single:
    return Single(value=value, result_meta=make_meta())


def items_result(items, *, total=None, truncated=False, reason=None, meta=None):
    return Items(
        items=items,
        count=len(items),
        total=len(items) if total is None else total,
        truncated=truncated,
        truncation_reason=reason,
        result_meta=meta or make_meta(),
    )


def processor_for(model, policy=None, *, max_bytes=65536, fields=("name",)):
    return build_result_processor(
        tool_name="sample",
        model=model,
        policy=policy or ToolResultPolicy(),
        application_policy=ResultPolicy(max_output_bytes=max_bytes),
        input_fields=fields,
    )


def test_processor_returns_empty_content_and_structured_public_fields():
    processor = processor_for(Single, fields=("value",))
    with bind_result_call("request-1"):
        result = processor.process(single("ok"))
    assert result.isError is False
    assert result.content == []
    assert result.structuredContent["value"] == "ok"
    assert result.structuredContent["result_meta"]["request_id"] == "request-1"
    assert result.structuredContent is not None
    assert result.structuredContent["value"] == "ok"


def test_processor_list_success_keeps_explicit_null_and_meta():
    processor = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(5, "truncate")))
    with bind_result_call("request-2"):
        result = processor.process(items_result([Item(name="a")]))
    data = result.structuredContent
    assert data["count"] == 1 and data["total"] == 1 and data["truncated"] is False
    assert data["truncation_reason"] is None
    assert data["items"][0]["note"] is None
    assert data["result_meta"]["request_id"] == "request-2"
    assert result.content == []


def test_processor_truncates_by_shared_query_limits_and_preserves_total():
    processor = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(2, "truncate")))
    with bind_result_call("request-3"):
        result = processor.process(items_result([Item(name=str(i)) for i in range(4)]))
    data = result.structuredContent
    assert data["count"] == 2 and data["total"] == 4 and data["truncated"] is True
    assert data["truncation_reason"] == "row_limit"
    assert [i["name"] for i in data["items"]] == ["0", "1"]


def test_processor_rejects_list_over_reject_mode_limit():
    processor = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(2, "reject")))
    with bind_result_call("request-4"):
        with pytest.raises(ToolFailure) as error:
            processor.process(items_result([Item(name=str(i)) for i in range(4)]))
    assert error.value.code is PublicErrorCode.LIMIT_EXCEEDED
    assert error.value.execution_state is ExecutionState.COMPLETED


def test_processor_rejects_truncated_lists_without_an_explicit_policy():
    processor = processor_for(Items)
    with bind_result_call("request-5"):
        with pytest.raises(ToolFailure) as error:
            processor.process(items_result([Item(name="a")], total=4, truncated=True, reason=TruncationReason.ROW_LIMIT))
    assert error.value.code is PublicErrorCode.LIMIT_EXCEEDED


def test_processor_maps_business_error_and_dependency_error_safely():
    processor = processor_for(Single, fields=("value",))
    with bind_result_call("request-6"):
        with pytest.raises(ToolFailure) as business:
            raise processor.classify(BusinessError(
                business_code="OUT_OF_STOCK", public_message="库存不足。", execution_state=ExecutionState.REJECTED,
            ), phase="business")
        with pytest.raises(ToolFailure) as dependency:
            raise processor.classify(DependencyError(
                DependencyErrorCode.QUERY_SCOPE_DENIED, ExecutionState.NOT_SENT, "请求不在范围内。",
            ), phase="business")
    assert business.value.code is PublicErrorCode.BUSINESS_ERROR
    assert business.value.business_code == "OUT_OF_STOCK"
    assert dependency.value.code is PublicErrorCode.ACCESS_DENIED


def test_processor_never_leaks_an_unexpected_exception_text():
    processor = processor_for(Single, fields=("value",))
    with bind_result_call("request-7"):
        with pytest.raises(ToolFailure) as error:
            processor.process(RuntimeError("https://secret.example/?signature=marker"))
    assert error.value.code is PublicErrorCode.INTERNAL_ERROR
    assert "secret" not in error.value.public_message


def test_processor_rejects_extra_fields_from_subclass_and_serializers():
    class ExtraItem(Item):
        leaked: str = "secret-marker"

    processor = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(5, "truncate")))
    with bind_result_call("request-8"):
        with pytest.raises(ToolFailure) as error:
            processor.process(items_result([ExtraItem(name="a")]))
    assert error.value.code is PublicErrorCode.INTERNAL_ERROR


class NarrowItem(OutputPolicy):
    def apply(self, result, context: OutputContext):
        assert isinstance(result, Single)
        if context.scope is None:
            raise DependencyError(
                DependencyErrorCode.QUERY_SCOPE_DENIED, ExecutionState.NOT_SENT, "缺少授权证据。"
            )
        return result


def test_output_policy_gets_only_trusted_context_and_can_be_denied():
    policy = ToolResultPolicy(output_policy=NarrowItem())
    processor = processor_for(Single, policy=policy, fields=("value",))
    with bind_result_call("request-9"):
        with pytest.raises(ToolFailure) as denied:
            processor.process(single("ok"))
    assert denied.value.code is PublicErrorCode.ACCESS_DENIED
    token = request_context.result_scope.set({"tier": "reader"})
    try:
        with bind_result_call("request-10"):
            result = processor.process(single("ok"))
    finally:
        request_context.result_scope.reset(token)
    assert result.structuredContent["value"] == "ok"


class WideningPolicy(OutputPolicy):
    def apply(self, result, context: OutputContext):
        return result.model_copy(update={"result_meta": result.result_meta.model_copy(update={"request_id": "forged"})})


def test_output_policy_cannot_change_result_meta():
    processor = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(5, "truncate"), output_policy=WideningPolicy()))
    with bind_result_call("request-11"):
        with pytest.raises(ToolFailure) as error:
            processor.process(items_result([Item(name="a")]))
    assert error.value.code is PublicErrorCode.INTERNAL_ERROR


def measured(items):
    from mcp.types import CallToolResult
    value = CallToolResult(
        content=[],
        structuredContent={
            "items": [i.model_dump(mode="json") for i in items],
            "count": len(items),
            "total": len(items),
            "truncated": False,
            "truncation_reason": None,
            "result_meta": None,
        },
        isError=False,
    )
    return value


def test_exact_output_limit_is_measured_on_actual_protocol_result():
    from app.core.results.limits import result_size
    with bind_result_call("request-12"):
        built = items_result([Item(name="a")])
        from mcp.types import CallToolResult
        exact = CallToolResult(content=[], structuredContent=built.model_dump(mode="json", by_alias=True), isError=False)
        size = result_size(exact)
        same = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(5, "truncate")), max_bytes=size)
        result = same.process(built)
        assert result.structuredContent["count"] == 1
        smaller = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(5, "truncate")), max_bytes=size - 1)
        with pytest.raises(ToolFailure) as error:
            smaller.process(built)
    assert error.value.code is PublicErrorCode.OUTPUT_TOO_LARGE
    assert error.value.execution_state is ExecutionState.COMPLETED


def test_size_truncation_keeps_longest_ordered_prefix_and_records_size_limit():
    with bind_result_call("request-13"):
        built = items_result([Item(name="a" * 10) for _ in range(4)])
        from mcp.types import CallToolResult
        from app.core.results.limits import result_size
        full = CallToolResult(content=[], structuredContent=built.model_dump(mode="json", by_alias=True), isError=False)
        size = result_size(full)
        processor = processor_for(Items, policy=ToolResultPolicy(query_limits=QueryLimits(10, "truncate")), max_bytes=size - 1)
        result = processor.process(built)
    data = result.structuredContent
    assert data["truncated"] is True and data["truncation_reason"] == "size_limit"
    assert data["count"] < 4 and data["total"] == 4
    assert data["items"] == [i.model_dump(mode="json") for i in built.items[:data["count"]]]
    assert result_size(result) <= size - 1


def test_summary_is_generated_once_from_the_final_result_and_dropped_when_it_does_not_fit():
    calls = []
    def summary(result):
        calls.append(result.count)
        return "摘要"
    with bind_result_call("request-14"):
        built = items_result([Item(name="a")])
        from mcp.types import CallToolResult
        from app.core.results.limits import result_size
        no_summary = CallToolResult(content=[], structuredContent=built.model_dump(mode="json", by_alias=True), isError=False)
        just_size = result_size(no_summary)
        processor = processor_for(Items, policy=ToolResultPolicy(
            query_limits=QueryLimits(1, "truncate"), summary_builder=summary), max_bytes=just_size)
        result = processor.process(built)
    assert calls == [1]
    assert result.content == []
    assert result.structuredContent["count"] == 1


def test_summary_error_is_internal_and_never_falls_back_to_raw_text():
    def fail(result):
        raise RuntimeError("secret-summary-marker")
    with bind_result_call("request-15"):
        processor = processor_for(Items, policy=ToolResultPolicy(
            query_limits=QueryLimits(1, "truncate"), summary_builder=fail))
        with pytest.raises(ToolFailure) as error:
            processor.process(items_result([Item(name="a")]))
    assert error.value.code is PublicErrorCode.INTERNAL_ERROR
    assert "secret" not in error.value.public_message


def test_naive_datetime_anywhere_in_public_output_is_rejected():
    class Timed(BaseModel):
        model_config = ConfigDict(extra="forbid")
        when: datetime
        result_meta: ResultMeta

    with bind_result_call("request-16"):
        processor = processor_for(Timed)
        with pytest.raises(ToolFailure) as error:
            processor.process(
                Timed(when=datetime(2026, 12, 19, 12, 0), result_meta=make_meta())
            )
    assert error.value.code is PublicErrorCode.INTERNAL_ERROR


class PagedItems(ListResult[Item]):
    page_info: PageInfo | None = None


def paged_result() -> PagedItems:
    return PagedItems(
        items=[Item(name="x" * 10) for _ in range(4)],
        count=4,
        total=4,
        truncated=False,
        truncation_reason=None,
        result_meta=make_meta(),
        page_info=PageInfo(has_next=False),
    )


def test_row_limit_invalidates_page_cursor_and_secondary_size_trim_keeps_size_reason():
    from app.core.results.limits import result_size

    policy = ToolResultPolicy(query_limits=QueryLimits(3, "truncate"))
    with bind_result_call("request-17"):
        first = processor_for(PagedItems, policy=policy).process(paged_result())
    assert first.structuredContent["count"] == 3
    assert first.structuredContent["truncation_reason"] == "row_limit"
    assert first.structuredContent["page_info"] == {"has_next": True, "next_cursor": None}

    with bind_result_call("request-18"):
        second = processor_for(
            PagedItems, policy=policy, max_bytes=result_size(first) - 1
        ).process(paged_result())
    assert second.structuredContent["truncated"] is True
    assert second.structuredContent["truncation_reason"] == "size_limit"
    assert second.structuredContent["count"] < 3
    assert second.structuredContent["total"] == 4
    assert second.structuredContent["page_info"]["next_cursor"] is None


def test_thousand_record_near_megabyte_result_is_measured_without_quadratic_work():
    import time

    with bind_result_call("request-19"):
        built = items_result([Item(name="x" * 960) for _ in range(1000)])
        processor = processor_for(
            Items,
            policy=ToolResultPolicy(query_limits=QueryLimits(1000, "truncate")),
            max_bytes=1048576,
        )
        started = time.perf_counter()
        result = processor.process(built)
        elapsed = time.perf_counter() - started
    assert result.structuredContent["count"] == 1000
    assert elapsed < 10


class ScopeValue(OutputPolicy):
    def apply(self, result, context: OutputContext):
        tier = context.scope["tier"] if context.scope else "none"
        assert result.value == tier
        return result


def test_concurrent_calls_keep_their_own_scope_context():
    processor = processor_for(
        Single, policy=ToolResultPolicy(output_policy=ScopeValue()), fields=("value",)
    )

    async def call(tier: str) -> str:
        token = request_context.result_scope.set({"tier": tier})
        try:
            with bind_result_call(f"request-{tier}"):
                await asyncio.sleep(0)
                return processor.process(single(tier)).structuredContent["value"]
        finally:
            request_context.result_scope.reset(token)

    async def run():
        return await asyncio.gather(call("a"), call("b"), call("c"))

    assert asyncio.run(run()) == ["a", "b", "c"]


@pytest.mark.parametrize("action", ["replace", "reorder", "fill", "total", "stale", "hide"])
def test_only_field_redaction_with_current_metadata_can_be_delivered(action):
    class Filter(OutputPolicy):
        def apply(self, result, context):
            if action == "replace":
                result.items[0].name = "other"
            if action == "reorder":
                return result.model_copy(update={"items": result.items[::-1]})
            if action == "fill":
                result.items[1].note = "other"
            if action == "total":
                return result.model_copy(update={"total": 3})
            if action == "hide":
                result.items[0].note = None
            return result

    processor = processor_for(Items, ToolResultPolicy(output_policy=Filter()))
    with bind_result_call("previous" if action == "stale" else "current"):
        value = items_result([Item(name="a", note="private"), Item(name="b")])
    with bind_result_call("current"):
        if action == "hide":
            assert processor.process(value).structuredContent["items"][0]["note"] is None
            return
        with pytest.raises(ToolFailure) as failure:
            processor.process(value)
        assert failure.value.code is PublicErrorCode.INTERNAL_ERROR
        assert failure.value.execution_state is ExecutionState.COMPLETED


def test_aliased_result_metadata_still_checks_current_request():
    class Aliased(BaseModel):
        model_config = ConfigDict(extra="forbid")
        result_meta: ResultMeta = Field(alias="metadata")

    class Keep(OutputPolicy):
        def apply(self, result, context):
            return result

    processor = processor_for(Aliased, ToolResultPolicy(output_policy=Keep()))
    with bind_result_call("current"):
        result = processor.process(Aliased(metadata=make_meta()))
    assert result.structuredContent["metadata"]["request_id"] == "current"
