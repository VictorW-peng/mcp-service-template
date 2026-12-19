"""The single business data-access boundary shared by all four adapters."""

from typing import Protocol

from .schemas import AlarmPage, DeviceStatusRecord


class EquipmentGateway(Protocol):
    async def get_status(self, workshop_id: str, device_id: str) -> DeviceStatusRecord: ...

    async def get_alarms(
        self, workshop_id: str, device_id: str, limit: int
    ) -> AlarmPage: ...
