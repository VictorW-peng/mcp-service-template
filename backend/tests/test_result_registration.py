from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict, Field

from app.core.application import create_app
from app.core.config import Settings, build_result_policy
from app.core.execution.query import QueryLimits
from app.core.results.models import ResultMeta
from app.core.results.policy import ToolResultPolicy
from app.extensions import (
    BusinessApp,
    ListResult,
    ModuleDefinition,
    ModuleSettings,
    ToolMetadata,
)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(description="value")
    result_meta: ResultMeta


class Answers(ListResult[Answer]):
    pass


class OpenAnswer(BaseModel):
    value: str


class DictAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payload: dict[str, str]


class AnyAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payload: Any


def build(register, settings=None):
    return create_app(
        settings or Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
        business=BusinessApp((ModuleDefinition("reg", register),)),
    )


def tool_with(result, return_annotation=Answer, *, structured_output=True, extra_options=None):
    def register(tools, context):
        options = dict(extra_options or {})
        if structured_output is not None:
            options["structured_output"] = structured_output

        def sample(value: str):
            """Return a sample value."""
            return Answer(value=value)

        sample.__annotations__["return"] = return_annotation
        tools.tool(
            name="sample", metadata=ToolMetadata(read_only=True), result=result, **options,
        )(sample)

    return build(register)


def test_result_enabled_tool_requires_structured_output_true():
    with pytest.raises(ValueError, match="structured_output"):
        tool_with(ToolResultPolicy(), structured_output=False)
    with pytest.raises(ValueError, match="structured_output"):
        tool_with(ToolResultPolicy(), structured_output=None)


@pytest.mark.parametrize("annotation", [str, dict, list[Answer], None])
def test_result_enabled_tool_requires_a_named_pydantic_model(annotation):
    with pytest.raises(ValueError):
        tool_with(ToolResultPolicy(), return_annotation=annotation)


def test_result_enabled_public_model_must_declare_top_level_result_meta():
    class NoMeta(BaseModel):
        model_config = ConfigDict(extra="forbid")
        value: str = Field(description="value")

    with pytest.raises(ValueError, match="result_meta"):
        tool_with(ToolResultPolicy(), return_annotation=NoMeta)


@pytest.mark.parametrize("model", [OpenAnswer, DictAnswer, AnyAnswer])
def test_result_enabled_tool_rejects_open_or_untyped_public_models(model):
    with pytest.raises(ValueError):
        tool_with(ToolResultPolicy(), return_annotation=model)


def test_query_limits_cannot_be_declared_for_an_ordinary_object():
    with pytest.raises(ValueError, match="query_limits"):
        tool_with(ToolResultPolicy(query_limits=QueryLimits(5, "truncate")), return_annotation=Answer)
    tool_with(
        ToolResultPolicy(query_limits=QueryLimits(5, "truncate")), return_annotation=Answers
    )


def test_tool_level_output_limit_cannot_widen_the_app_limit():
    settings = Settings(
        security_bearer_token="protocol-test-token", nacos_enabled=False,
        mcp_max_output_bytes=1000,
    )
    assert build_result_policy(settings).max_output_bytes == 1000
    def register(tools, context):
        @tools.tool(
            name="sample", metadata=ToolMetadata(read_only=True),
            structured_output=True, result=ToolResultPolicy(max_output_bytes=1001),
        )
        def sample(value: str) -> Answer:
            """Return a sample value."""
            return Answer(value=value)

    with pytest.raises(ValueError, match="widen"):
        build(register, settings=settings)


def test_application_and_tool_limits_are_separate_and_inherited():
    captured = []
    settings = Settings(
        security_bearer_token="protocol-test-token", nacos_enabled=False,
        mcp_max_output_bytes=1000,
    )
    def register(tools, context):
        captured.append(context.results.max_output_bytes)
        @tools.tool(
            name="sample", metadata=ToolMetadata(read_only=True),
            structured_output=True, result=ToolResultPolicy(max_output_bytes=500),
        )
        def sample(value: str) -> Answer:
            """Return a sample value."""
            return Answer(value=value)
    app = build(register, settings=settings)
    assert captured == [1000]
    assert app.state.result_policy.max_output_bytes == 1000


class LimitedSettings(ModuleSettings):
    max_output_bytes: int | None = None


def test_module_result_max_bytes_callback_tightens_loaded_settings(monkeypatch):
    monkeypatch.setenv("REG_MAX_OUTPUT_BYTES", "900")
    captured = []
    def register(tools, context):
        captured.append(context.results.max_output_bytes)
        @tools.tool(
            name="sample", metadata=ToolMetadata(read_only=True), structured_output=True,
            result=ToolResultPolicy(),
        )
        def sample(value: str) -> Answer:
            """Return a sample value."""
            return Answer(value=value)
    app = create_app(
        Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
        business=BusinessApp((ModuleDefinition(
            "reg", register, LimitedSettings,
            result_max_bytes=lambda config: config.max_output_bytes,
        ),)),
    )
    assert captured == [900]
    assert app.state.result_policy.max_output_bytes == 65536


def test_module_result_callback_cannot_widen_the_application_limit():
    with pytest.raises(ValueError, match="widen"):
        create_app(
            Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
            business=BusinessApp((ModuleDefinition(
                "reg", lambda tools, context: None, LimitedSettings,
                result_max_bytes=lambda config: 65537,
            ),)),
        )


def test_module_result_callback_must_be_callable():
    with pytest.raises(ValueError, match="result_max_bytes"):
        create_app(
            Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
            business=BusinessApp((ModuleDefinition(
                "reg", lambda tools, context: None, result_max_bytes=123,
            ),)),
        )


@pytest.mark.parametrize("bad", [0, 1048577, True, 1.5, "65536.0", ""] )
def test_mcp_max_output_bytes_rejects_bad_values(bad):
    with pytest.raises(Exception):
        Settings(mcp_max_output_bytes=bad)


def test_mcp_max_output_bytes_parses_environment_integer_text():
    assert Settings(mcp_max_output_bytes="65536").mcp_max_output_bytes == 65536
    assert Settings().mcp_max_output_bytes == 65536
