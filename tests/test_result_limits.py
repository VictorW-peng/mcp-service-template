import json
from datetime import datetime, timezone

from mcp.types import CallToolResult, TextContent

from app.core.results.limits import longest_fitting_prefix, rebuild_list_result, result_size
from app.core.results.models import ListResult, ResultMeta, ResultSource, TruncationReason


class Sizes(ListResult[int]):
    pass


def meta():
    return ResultMeta(
        sources=[ResultSource(code="test", name="test")],
        data_time=None,
        generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        request_id="r",
    )


def test_longest_fitting_prefix_returns_the_largest_fitting_length_with_logarithmic_probes():
    probes = []

    def fits(n):
        probes.append(n)
        return n <= 7

    assert longest_fitting_prefix(10, fits) == 7
    assert longest_fitting_prefix(7, fits) == 7
    assert longest_fitting_prefix(1, lambda n: False) is None
    assert len(probes) < 20


def test_result_size_counts_utf8_and_all_protocol_result_fields():
    value = CallToolResult(
        content=[TextContent(type="text", text="中文😀")],
        structuredContent={"value": None, "text": "中文😀"},
        isError=False,
        _meta={"app/tool_result": {"x": "y"}},
    )
    payload = value.model_dump(mode="json", by_alias=True, exclude_none=True)
    expected = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert result_size(value) == len(expected)
    assert b"null" in expected
    assert "中文😀".encode("utf-8") in expected


def test_rebuild_list_result_revalidates_count_total_and_truncation_reason():
    value = Sizes(
        items=[1, 2, 3, 4], count=4, total=4, truncated=False, truncation_reason=None,
        result_meta=meta(),
    )
    rebuilt = rebuild_list_result(
        value, items=[1, 2], truncated=True, truncation_reason=TruncationReason.SIZE_LIMIT
    )
    assert rebuilt.count == 2 and rebuilt.total == 4
    assert rebuilt.truncated is True and rebuilt.truncation_reason is TruncationReason.SIZE_LIMIT
    assert value.count == 4  # original is not mutated
