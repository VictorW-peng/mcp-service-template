"""Register authorized equipment tools with strict top-level inputs."""

from typing import Annotated

from pydantic import AfterValidator, Field

from app.extensions import (
    CallRunner,
    ModuleContext,
    QueryLimits,
    ToolAccessPolicy,
    ToolMetadata,
    ToolRegistry,
    ToolResultPolicy,
)

from .config import EquipmentSettings
from .resources import effective_policy
from .operations import EquipmentAccess
from .schemas import AcknowledgeAlarmResult, AlarmResult, DeviceStatus
from .service import EquipmentService, HTTP_RESULT_SOURCE, MOCK_RESULT_SOURCE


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


def _result_source(settings: EquipmentSettings):
    if settings.source == "http" and not settings.http_mock_enabled:
        return HTTP_RESULT_SOURCE
    return MOCK_RESULT_SOURCE


def register_tools(tools: ToolRegistry, context: ModuleContext[EquipmentSettings]) -> None:
    policy = effective_policy(context.execution, context.settings)
    limits = QueryLimits(max_rows=policy.query_max_rows, overflow_mode="truncate")
    provider = context.resources.provider("equipment.gateway")
    budget_runner = CallRunner(policy, name="equipment.call")
    access = EquipmentAccess(context)
    service = EquipmentService(
        provider,
        limits,
        budget_runner=budget_runner,
        check_access=lambda: access.operations().require_access(),
        result_source=_result_source(context.settings),
    )
    timeout_text = f"{policy.timeout_seconds:g}"
    limit_text = str(limits.max_rows)

    @tools.tool(
        name="status",
        title="查询设备状态",
        metadata=ToolMetadata(read_only=True, open_world=True),
        description=(
            "用途：查询指定设备的当前运行状态，供 Agent 业务代码在对话前预查。\n"
            "对象：W01/A08、W01/B09 的设备状态；只读，不修改设备。\n"
            "边界：仅接受 workshop_id 与 device_id，范围外返回 ACCESS_DENIED；"
            "上游异常只返回稳定错误标识。\n"
            f"单位与限额：status 为非空文本；单次调用总预算 {timeout_text} 秒。"
        ),
        structured_output=True,
        access=ToolAccessPolicy(authorize=access),
        result=ToolResultPolicy(),
    )
    async def status(workshop_id: WorkshopId, device_id: DeviceId) -> DeviceStatus:
        return await service.get_status(workshop_id, device_id)

    @tools.tool(
        name="alarms",
        title="查询设备告警",
        metadata=ToolMetadata(read_only=True, open_world=True),
        description=(
            "用途：查询指定设备当前可公开的告警，供模型按需向用户解释。\n"
            "对象：W01/A08、W01/B09 的告警；只读，仅返回 alarm_ref、alarm_code、level、message、"
            "occurred_at。\n"
            "边界：仅接受 workshop_id 与 device_id，不接受地址、SQL、分页或限额参数；"
            "范围外返回 ACCESS_DENIED。\n"
            f"单位与限额：count 单位为条且等于 items 长度，total 为同范围可信总数，"
            f"truncated 表示还有未交付记录；最多返回 {limit_text} 条，"
            f"超出时以 row_limit 截断。单次调用总预算 {timeout_text} 秒。"
        ),
        structured_output=True,
        access=ToolAccessPolicy(authorize=access),
        result=ToolResultPolicy(query_limits=limits),
    )
    async def alarms(workshop_id: WorkshopId, device_id: DeviceId) -> AlarmResult:
        return await service.get_alarms(workshop_id, device_id)

    @tools.tool(
        metadata=ToolMetadata(read_only=False, idempotent=True, destructive=False, open_world=False),
        access=ToolAccessPolicy(authorize=access, confirmation_required=True, operation_id_required=True),
        structured_output=True,
    )
    async def acknowledge_alarm(
        workshop_id: WorkshopId, device_id: DeviceId,
        alarm_ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$", description="告警事件引用。")],
    ) -> AcknowledgeAlarmResult:
        """确认指定设备的一条模拟告警。需要用户确认和稳定操作标识，结果未知时先查回执。"""
        return await access.acknowledge()
