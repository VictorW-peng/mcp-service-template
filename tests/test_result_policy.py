import pytest
from pydantic import BaseModel, ConfigDict

from app.core.execution.query import QueryLimits
from app.core.results.models import ResultMeta
from app.core.results.policy import (
    DEFAULT_MAX_OUTPUT_BYTES,
    HARD_MAX_OUTPUT_BYTES,
    ResultPolicy,
    ToolResultPolicy,
)
from app.core.results.output import OutputContext, OutputPolicy
from app.core.results.processor import build_result_processor


class Narrower(OutputPolicy):
    def apply(self, result, context):
        return result


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str
    result_meta: ResultMeta


class Answers(Question):
    pass


class QuestionList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pass


def test_result_policy_defaults_to_64_kib_and_is_immutable():
    policy = ResultPolicy()
    assert policy.max_output_bytes == DEFAULT_MAX_OUTPUT_BYTES == 65536
    with pytest.raises(Exception):
        policy.max_output_bytes = 1
    assert policy.with_overrides(max_output_bytes=None) == policy
    assert policy.with_overrides(max_output_bytes=100).max_output_bytes == 100
    assert policy.max_output_bytes == 65536


@pytest.mark.parametrize("value", [0, -1, 1048577, True, False, 1.5, "10"])
def test_result_policy_rejects_invalid_or_over_hard_limit_values(value):
    with pytest.raises(ValueError):
        ResultPolicy(max_output_bytes=value)
    with pytest.raises(ValueError):
        ResultPolicy().with_overrides(max_output_bytes=value)


def test_result_policy_cannot_be_widened():
    policy = ResultPolicy(max_output_bytes=10)
    with pytest.raises(ValueError, match="widened"):
        policy.with_overrides(max_output_bytes=11)
    assert ResultPolicy(max_output_bytes=HARD_MAX_OUTPUT_BYTES).max_output_bytes == 1048576


def test_tool_result_policy_defaults_are_inherited_and_frozen():
    policy = ToolResultPolicy()
    assert policy.query_limits is None
    assert policy.max_output_bytes is None
    assert policy.output_policy is None
    assert policy.summary_builder is None
    with pytest.raises(Exception):
        policy.max_output_bytes = 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query_limits": "x"},
        {"query_limits": QueryLimits(1, "truncate"), "max_output_bytes": 0},
        {"max_output_bytes": 1048577},
        {"output_policy": object()},
        {"summary_builder": 1},
    ],
)
def test_tool_result_policy_rejects_invalid_declarations(kwargs):
    with pytest.raises(ValueError):
        ToolResultPolicy(**kwargs)


def test_tool_result_policy_accepts_declared_callbacks():
    policy = ToolResultPolicy(
        query_limits=QueryLimits(1, "truncate"),
        max_output_bytes=100,
        output_policy=Narrower(),
        summary_builder=lambda result: "summary",
    )
    assert policy.max_output_bytes == 100


def test_tool_result_policy_rejects_async_or_wrong_arity_summary_builders():
    async def asynchronous(result):
        return "summary"

    def no_arguments():
        return "summary"

    with pytest.raises(ValueError, match="synchronous"):
        ToolResultPolicy(summary_builder=asynchronous)
    with pytest.raises(ValueError, match="exactly one argument"):
        ToolResultPolicy(summary_builder=no_arguments)
    with pytest.raises(ValueError, match="exactly one argument"):
        ToolResultPolicy(summary_builder=lambda: "summary")


def test_tool_result_policy_rejects_an_incompatible_output_policy_signature():
    class WrongSignature(OutputPolicy):
        def apply(self, result):
            return result

    with pytest.raises(ValueError, match="output_policy.apply"):
        ToolResultPolicy(output_policy=WrongSignature())


def test_build_result_processor_rejects_query_limits_for_a_normal_model():
    with pytest.raises(ValueError, match="query_limits"):
        build_result_processor(
            tool_name="q", model=Question,
            policy=ToolResultPolicy(query_limits=QueryLimits(5, "truncate")),
            application_policy=ResultPolicy(), input_fields=(),
        )


def test_build_result_processor_rejects_a_wider_tool_limit():
    with pytest.raises(ValueError, match="widen"):
        build_result_processor(
            tool_name="q", model=Question, policy=ToolResultPolicy(max_output_bytes=101),
            application_policy=ResultPolicy(max_output_bytes=100), input_fields=(),
        )


def test_output_context_is_immutable_and_scope_is_read_only():
    context = OutputContext(tool_name="t", request_id="r", scope={"field": "x"})
    assert context.scope["field"] == "x"
    with pytest.raises(TypeError):
        context.scope["field"] = "y"
    with pytest.raises(Exception):
        context.tool_name = "other"


def test_build_result_processor_requires_forbid_on_nested_models_and_rejects_dict_fields():
    class Open(BaseModel):
        value: str
    with pytest.raises(ValueError, match="forbid"):
        build_result_processor(
            tool_name="q", model=Open, policy=ToolResultPolicy(),
            application_policy=ResultPolicy(), input_fields=(),
        )

    class DictModel(BaseModel):
        model_config = ConfigDict(extra="forbid")
        payload: dict[str, str]
    with pytest.raises(ValueError, match="dict"):
        build_result_processor(
            tool_name="q", model=DictModel, policy=ToolResultPolicy(),
            application_policy=ResultPolicy(), input_fields=(),
        )
