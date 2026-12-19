"""Register the two read-only equipment tools with strict top-level inputs."""

from typing import Annotated

from pydantic import AfterValidator, Field

from app.extensions import (
    CallRunner,
    DependencyError,
    ModuleContext,
    QueryLimits,
    ToolMetadata,
    ToolRegistry,
)

from .config import EquipmentSettings
from .errors import as_public_tool_error
from .resources import effective_policy
from .schemas import AlarmResult, DeviceStatus
from .service import EquipmentService


def _strip_nonblank(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("device identifier must not be blank")
    return stripped


WorkshopId = Annotated[
    str,
    Field(min_length=1, description="车间编号，只能是 W01。"),
    AfterValidator(_strip_nonblank),
]
DeviceId = Annotated[
    str,
    Field(min_length=1, description="设备编号，只能是 A08 或 B09。"),
    AfterValidator(_strip_nonblank),
]


def register_tools(tools: ToolRegistry, context: ModuleContext[EquipmentSettings]) -> None:
    policy = effective_policy(context.execution, context.settings)
    limits = QueryLimits(max_rows=policy.query_max_rows, overflow_mode="truncate")
    provider = context.resources.provider("equipment.gateway")
    budget_runner = CallRunner(policy, name="equipment.call")
    service = EquipmentService(provider, limits, budget_runner=budget_runner)
    timeout_text = f"{policy.timeout_seconds:g}"
    limit_text = str(limits.max_rows)

    @tools.tool(
        name="status",
        title="查询设备状态",
        metadata=ToolMetadata(read_only=True, open_world=True),
        description=(
            "用途：查询指定设备的当前运行状态，供 Agent 业务代码在对话前预查。\n"
            "对象：W01/A08、W01/B09 的设备状态；只读，不修改设备。\n"
            "边界：仅接受 workshop_id 与 device_id，范围外返回 QUERY_SCOPE_DENIED；"
            "上游异常只返回稳定错误标识。\n"
            f"单位与限额：status 为非空文本；单次调用总预算 {timeout_text} 秒。"
        ),
        structured_output=True,
        strict_input=True,
    )
    async def status(workshop_id: WorkshopId, device_id: DeviceId) -> DeviceStatus:
        try:
            return await service.get_status(workshop_id, device_id)
        except DependencyError as error:
            raise as_public_tool_error(error) from None

    @tools.tool(
        name="alarms",
        title="查询设备告警",
        metadata=ToolMetadata(read_only=True, open_world=True),
        description=(
            "用途：查询指定设备当前可公开的告警，供模型按需向用户解释。\n"
            "对象：W01/A08、W01/B09 的告警；只读，仅返回 alarm_code、level、message、"
            "occurred_at。\n"
            "边界：仅接受 workshop_id 与 device_id，不接受地址、SQL、分页或限额参数；"
            "范围外返回 QUERY_SCOPE_DENIED。\n"
            f"单位与限额：count 单位为条且等于 items 长度，truncated 表示还有未交付记录；"
            f"最多返回 {limit_text} 条，超出时截断。单次调用总预算 {timeout_text} 秒。"
        ),
        structured_output=True,
        strict_input=True,
    )
    async def alarms(workshop_id: WorkshopId, device_id: DeviceId) -> AlarmResult:
        try:
            return await service.get_alarms(workshop_id, device_id)
        except DependencyError as error:
            raise as_public_tool_error(error) from None
