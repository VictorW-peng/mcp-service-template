from datetime import datetime, timedelta, timezone

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.request_context import result_call
from app.core.results.models import (
    ListResult,
    PageInfo,
    ResultMeta,
    ResultSource,
    TruncationReason,
    build_result_meta,
)


def source(code="warehouse", name="仓库系统") -> ResultSource:
    return ResultSource(code=code, name=name)


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


class Rows(ListResult[Row]):
    pass


def meta(sources=None, data_time=None):
    return build_result_meta(sources=sources or [source()], data_time=data_time)


def test_build_result_meta_uses_the_call_identity_and_utc_generation_time():
    before = datetime.now(timezone.utc)
    with result_call("public-request-1"):
        value = build_result_meta(
            sources=[source()],
            data_time=datetime(2026, 12, 18, 9, 30, tzinfo=timezone(timedelta(hours=8))),
        )
    after = datetime.now(timezone.utc)
    assert value.request_id == "public-request-1"
    assert value.generated_at.utcoffset() == timedelta(0)
    assert before <= value.generated_at <= after
    assert value.data_time.utcoffset() == timedelta(hours=8)
    assert value.source_ref is None


def test_build_result_meta_requires_an_active_public_call_context():
    with pytest.raises(RuntimeError, match="active result tool call"):
        build_result_meta(sources=[source()], data_time=None)


def test_call_context_is_restored_after_a_successful_or_failed_call():
    with result_call("outer"):
        with result_call("inner"):
            assert build_result_meta(sources=[source()], data_time=None).request_id == "inner"
        assert build_result_meta(sources=[source()], data_time=None).request_id == "outer"


@pytest.mark.parametrize("bad", [datetime.now(), datetime.now().replace(tzinfo=None)])
def test_data_time_must_be_timezone_aware(bad):
    with result_call("r"), pytest.raises(ValidationError, match="timezone"):
        build_result_meta(sources=[source()], data_time=bad)


def test_generated_at_must_be_utc_and_is_normalised():
    value = ResultMeta(
        sources=[source()],
        data_time=None,
        generated_at=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
        request_id="r",
    )
    assert value.generated_at.utcoffset() == timedelta(0)
    with pytest.raises(ValidationError, match="UTC"):
        ResultMeta(
            sources=[source()],
            data_time=None,
            generated_at=datetime(2026, 12, 19, 12, 0, tzinfo=timezone(timedelta(hours=8))),
            request_id="r",
        )


def test_result_meta_is_strict_and_keeps_explicit_nulls_in_json():
    with result_call("r"):
        value = meta()
    data = value.model_dump(mode="json")
    assert data["data_time"] is None
    assert data["source_ref"] is None
    assert set(data) == {"sources", "data_time", "generated_at", "request_id", "source_ref"}
    assert data["generated_at"].endswith("Z")
    with pytest.raises(ValidationError):
        ResultMeta.model_validate({**data, "extra": "x"})


@pytest.mark.parametrize("code,name", [(" ", "x"), ("x", " ")])
def test_sources_are_non_blank_bounded_and_trimmed(code, name):
    with pytest.raises(ValidationError):
        ResultSource(code=code, name=name)
    assert ResultSource(code="  id  ", name="  name  ") == ResultSource(code="id", name="name")
    with pytest.raises(ValidationError):
        ResultSource(code="x" * 65, name="x")
    with pytest.raises(ValidationError):
        ResultSource(code="x", name="x" * 129)


def test_result_meta_requires_at_least_one_source():
    with result_call("r"):
        with pytest.raises(ValidationError):
            build_result_meta(sources=[], data_time=None)


def _rows(**overrides):
    values = dict(
        items=[Row(value="a"), Row(value="b")],
        count=2,
        total=2,
        truncated=False,
        truncation_reason=None,
        result_meta=None,
    )
    values.update(overrides)
    with result_call("r"):
        values["result_meta"] = values["result_meta"] or meta()
    return Rows(**values)


def test_list_result_accepts_complete_and_known_partial_lists():
    complete = _rows()
    assert complete.count == len(complete.items) == complete.total == 2
    partial = _rows(
        items=[Row(value="a")], count=1, total=4, truncated=True,
        truncation_reason=TruncationReason.ROW_LIMIT,
    )
    assert partial.truncated and partial.truncation_reason is TruncationReason.ROW_LIMIT
    unknown = _rows(
        items=[Row(value="a")], count=1, total=None, truncated=True,
        truncation_reason=TruncationReason.SIZE_LIMIT,
    )
    assert unknown.total is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"count": 1},
        {"count": -1},
        {"truncated": True},
        {"truncated": False, "truncation_reason": TruncationReason.ROW_LIMIT},
        {"total": 1},
        {"total": None},
        {"truncated": True, "truncation_reason": TruncationReason.ROW_LIMIT, "total": 2},
        {"truncated": True, "truncation_reason": TruncationReason.ROW_LIMIT, "total": 1},
    ],
)
def test_list_result_rejects_contradictory_completeness_facts(overrides):
    with pytest.raises(ValidationError):
        _rows(**overrides)


def test_page_info_only_allows_cursor_when_more_and_rejects_extra_fields():
    assert PageInfo(has_next=True, next_cursor="opaque").has_next is True
    assert PageInfo(has_next=False).next_cursor is None
    with pytest.raises(ValidationError):
        PageInfo(has_next=False, next_cursor="opaque")
    with pytest.raises(ValidationError):
        PageInfo(has_next=True, next_cursor="opaque", extra=True)


def test_public_list_subclass_has_named_schema_and_forbids_extra_fields():
    schema = Rows.model_json_schema()
    assert schema["title"] == "Rows"
    assert schema["additionalProperties"] is False
    payload = _rows().model_dump(mode="json")
    assert set(payload) == {
        "items", "count", "total", "truncated", "truncation_reason", "result_meta"
    }
    payload["extra"] = "x"
    with pytest.raises(ValidationError):
        Rows.model_validate(payload)


def test_embedded_extra_fields_are_rejected():
    payload = _rows().model_dump(mode="json")
    payload["items"][0]["extra"] = "x"
    with pytest.raises(ValidationError):
        Rows.model_validate(payload)


def test_copied_result_context_expires_on_exception_without_revoking_outer():
    from contextvars import copy_context

    from app.core.results.processor import bind_result_call, current_result_call

    with bind_result_call("outer"):
        with pytest.raises(ValueError):
            with bind_result_call("inner"):
                copied = copy_context()
                assert copied.run(meta).request_id == "inner"
                raise ValueError
        assert meta().request_id == current_result_call().request_id == "outer"
        for read in (meta, current_result_call):
            with pytest.raises(RuntimeError):
                copied.run(read)
