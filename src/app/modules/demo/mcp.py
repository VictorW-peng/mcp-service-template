"""Register the demo tools on the application's single MCP server."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, TypeVar

from pydantic import AfterValidator, BaseModel, Field, ValidationError

from app.extensions import ModuleContext, PublicToolError, ToolMetadata, ToolRegistry
from app.modules.demo.config import DemoSettings
from app.modules.demo.errors import DemoError, ErrorCode
from app.modules.demo.schemas import EchoInput, EchoResult, SumInput, SumResult
from app.modules.demo.service import DemoService

Result = TypeVar("Result", bound=BaseModel)
_INVALID_REQUEST = f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。"


def _validate_text(value: str) -> str:
    if not 1 <= len(value) <= 2000:
        raise PublicToolError(_INVALID_REQUEST)
    return value


def _validate_numbers(value: list[float]) -> list[float]:
    if not value:
        raise PublicToolError(_INVALID_REQUEST)
    return value


Text = Annotated[
    str,
    Field(
        description="要回显的文本，按字符计，长度 1–2000。",
        json_schema_extra={"minLength": 1, "maxLength": 2000},
    ),
    AfterValidator(_validate_text),
]
Numbers = Annotated[
    list[float],
    Field(
        description="要求和的数字列表，至少 1 项；元素个数上限由 DEMO_MAX_ITEMS 配置决定。",
        json_schema_extra={"minItems": 1},
    ),
    AfterValidator(_validate_numbers),
]
Uppercase = Annotated[bool, Field(description="为 true 时把文本转为大写；默认 false。")]


def _call(tool: str, run: Callable[[], Result]) -> Result:
    """Run one tool call and translate failures into stable public codes."""
    try:
        result = run()
    except ValidationError:
        raise PublicToolError(_INVALID_REQUEST) from None
    except DemoError as exc:
        raise PublicToolError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise PublicToolError(f"{ErrorCode.INTERNAL_ERROR.value}: {tool} 执行失败。") from None
    return result


def register_tools(tools: ToolRegistry, context: ModuleContext[DemoSettings]) -> None:
    service = DemoService(context.settings.max_items)

    @tools.tool(
        name="echo",
        title="文本回显",
        metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True,
    )
    def echo(text: Text, uppercase: Uppercase = False) -> EchoResult:
        """用途：回显一段文本，或把文本转为大写，用于确认 MCP 调用链路。

        对象：单个纯文本字符串；不用于文件、凭据或批量数据。
        边界：空文本和超过 2000 个字符的输入返回 DEMO_INVALID_REQUEST。
        单位与限额：长度按字符计，1–2000 个字符。
        """
        return _call("echo", lambda: service.echo(EchoInput(text=text, uppercase=uppercase)))

    @tools.tool(
        name="sum_numbers",
        title="数字求和",
        metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True,
    )
    def sum_numbers(numbers: Numbers) -> SumResult:
        """用途：对一组数字求和并返回合计与个数。

        对象：数字列表；不读取外部数据，也不解释业务统计口径。
        边界：空列表返回 DEMO_INVALID_REQUEST；超过配置上限返回 DEMO_LIMIT_EXCEEDED。
        单位与限额：数字个数按项计，至少 1 项，最多由 DEMO_MAX_ITEMS 配置决定（默认 50 项）。
        """
        return _call("sum_numbers", lambda: service.summarize(SumInput(numbers=numbers)))
