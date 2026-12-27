"""Room average and status."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass

from .entity import ZoneEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    for zone in entry.runtime_data.zones.values():
        async_add_entities([Average(zone), Status(zone)], config_subentry_id=zone.id)


class Average(ZoneEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, zone) -> None:
        super().__init__(zone, "average", "Average")
        self._attr_native_unit_of_measurement = zone.controller.unit

    @property
    def available(self) -> bool:
        return self.zone.average is not None

    @property
    def native_value(self) -> float | None:
        return None if self.zone.average is None else round(self.zone.average, 2)


class Status(ZoneEntity, SensorEntity):
    _attr_icon = "mdi:information-outline"

    def __init__(self, zone) -> None:
        super().__init__(zone, "status", "Status")

    @property
    def native_value(self) -> str:
        return self.zone.status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"offset": self.zone.state.offset, "last_sent": dict(self.zone.state.sent)}
