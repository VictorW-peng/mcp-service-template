"""An independent module with nested objects and enums for MCP-02 tests."""

from enum import Enum

from pydantic import BaseModel, Field

from app.extensions import ModuleDefinition, ToolMetadata


class AlertLevel(str, Enum):
    LOW = "low"
    HIGH = "high"


class AlertFilter(BaseModel):
    level: AlertLevel = Field(default=AlertLevel.LOW, description="要筛选的告警级别。")
    keyword: str | None = Field(default=None, description="可选的文本关键字。")


class AlertPage(BaseModel):
    matched: int = Field(description="匹配的告警条数，单位条。")
    level: AlertLevel = Field(description="本次筛选使用的告警级别。")


def register_tools(tools, context):
    @tools.tool(
        name="query_alerts",
        title="查询告警",
        metadata=ToolMetadata(read_only=True, open_world=False),
        description=(
            "用途：按级别筛选告警。\n"
            "对象：告警列表。\n"
            "边界：只读查询，不修改告警。\n"
            "单位与限额：返回条数单位条，limit 按条计，1–100 条。"
        ),
    )
    def query_alerts(filter: AlertFilter, limit: int = 10) -> AlertPage:
        """按告警级别查询，返回匹配条数与使用的级别。"""
        return AlertPage(matched=min(limit, 100), level=filter.level)


module = ModuleDefinition("nested_contract", register_tools)
