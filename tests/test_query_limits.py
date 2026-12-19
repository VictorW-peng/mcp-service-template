import pytest

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.query import QueryLimits, QueryPage


def test_query_limits_validate_bounds_and_modes():
    assert QueryLimits(1, "truncate").max_rows == 1
    assert QueryLimits(1000, "reject").overflow_mode == "reject"
    for value in (0, 1001, True, "100"):
        with pytest.raises(ValueError):
            QueryLimits(value, "truncate")
    with pytest.raises(ValueError):
        QueryLimits(10, "drop")


def test_exact_limit_without_more_is_complete_and_overflow_follows_mode():
    limits = QueryLimits(2, "truncate")
    assert limits.select([1, 2], has_more=False).items == (1, 2)
    assert limits.select([1, 2], has_more=False).truncated is False
    overflow = limits.select([1, 2], has_more=True)
    assert overflow.items == (1, 2) and overflow.truncated is True
    clipped = limits.select([1, 2, 3], has_more=True)
    assert clipped.items == (1, 2) and clipped.truncated is True


def test_reject_mode_refuses_overflow_without_claiming_completion_first():
    limits = QueryLimits(2, "reject")
    assert limits.select([1, 2], has_more=False).truncated is False
    with pytest.raises(DependencyError) as error:
        limits.select([1, 2], has_more=True)
    assert error.value.code is DependencyErrorCode.QUERY_LIMIT_EXCEEDED
    assert error.value.execution_state is ExecutionState.COMPLETED
    with pytest.raises(DependencyError):
        limits.select([1, 2, 3], has_more=False)


def test_requested_limit_above_cap_is_rejected_before_io():
    limits = QueryLimits(2, "truncate")
    assert limits.validate_requested(2) == 2
    with pytest.raises(DependencyError) as error:
        limits.validate_requested(3)
    assert error.value.code is DependencyErrorCode.QUERY_LIMIT_EXCEEDED
    assert error.value.execution_state is ExecutionState.NOT_SENT


@pytest.mark.asyncio
async def test_collect_reads_pages_until_limit_and_marks_truncation():
    calls = []

    async def fetch(cursor):
        calls.append(cursor)
        if cursor is None:
            return QueryPage((1, 2), True, "c2")
        return QueryPage((3,), True, "c3")

    page = await QueryLimits(2, "truncate").collect(fetch)
    assert page.items == (1, 2)
    assert page.truncated is True
    assert calls == [None]


@pytest.mark.asyncio
async def test_collect_reads_exactly_to_the_end_without_false_truncation():
    async def fetch(cursor):
        if cursor is None:
            return QueryPage((1,), True, "two")
        assert cursor == "two"
        return QueryPage((2,), False)

    page = await QueryLimits(2, "truncate").collect(fetch)
    assert page.items == (1, 2)
    assert page.truncated is False


@pytest.mark.asyncio
async def test_collect_rejects_repeated_missing_or_looping_cursor():
    for page in (QueryPage((1,), True, None), QueryPage((1,), True, "")):
        with pytest.raises(DependencyError) as error:
            await QueryLimits(5, "truncate").collect(lambda _cursor, p=page: _ready(p))
        assert error.value.code is DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE

    async def loop(cursor):
        return QueryPage((1,), True, "same")

    with pytest.raises(DependencyError):
        await QueryLimits(5, "truncate").collect(loop)

    async def repeat_second(cursor):
        if cursor is None:
            return QueryPage((1,), True, "a")
        return QueryPage((1,), True, "a")

    with pytest.raises(DependencyError):
        await QueryLimits(5, "truncate").collect(repeat_second)


@pytest.mark.asyncio
async def test_collect_rejects_an_empty_page_that_claims_more():
    async def fetch(cursor):
        return QueryPage((), True, "next")

    with pytest.raises(DependencyError):
        await QueryLimits(5, "truncate").collect(fetch)


async def _ready(page):
    return page
