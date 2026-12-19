from datetime import timezone

import pytest

from app.core.results.models import ResultMeta
from app.core.results.output import (
    OutputContext,
    check_timezone_aware_times,
    return_model_for,
    validate_public_model,
)


def test_output_context_keeps_a_read_only_scope_and_does_not_accept_bad_arguments():
    context = OutputContext(tool_name="tool", request_id="r", scope={"tenant": "a"})
    with pytest.raises(TypeError):
        context.scope["tenant"] = "b"
    with pytest.raises(ValueError):
        OutputContext(tool_name="", request_id="r")
    with pytest.raises(ValueError):
        OutputContext(tool_name="t", request_id="r", scope=["bad"])


def test_return_model_for_only_accepts_named_pydantic_models():
    from pydantic import BaseModel, ConfigDict

    class Model(BaseModel):
        model_config = ConfigDict(extra="forbid")
        value: str

    def good(x: str) -> Model:
        return Model(value=x)

    def bad(x: str) -> str:
        return x

    assert return_model_for(good) is Model
    with pytest.raises(ValueError):
        return_model_for(bad)


def test_validate_public_model_accepts_nested_closed_models_and_rejects_any():
    from pydantic import BaseModel, ConfigDict

    class Child(BaseModel):
        model_config = ConfigDict(extra="forbid")
        when: __import__("datetime").datetime

    class Parent(BaseModel):
        model_config = ConfigDict(extra="forbid")
        children: list[Child]
        result_meta: ResultMeta

    class Bad(BaseModel):
        model_config = ConfigDict(extra="forbid")
        children: list[object]

    validate_public_model(Parent)
    with pytest.raises(ValueError):
        validate_public_model(Bad)


def test_check_timezone_aware_times_rejects_naive_datetime_nested_in_list():
    from datetime import datetime
    from pydantic import BaseModel, ConfigDict

    class Child(BaseModel):
        model_config = ConfigDict(extra="forbid")
        when: datetime

    child = Child.model_construct(when=datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        check_timezone_aware_times([child], list[Child])
    aware = child.model_copy(update={"when": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    check_timezone_aware_times([aware], list[Child])
