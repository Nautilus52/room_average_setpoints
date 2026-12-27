"""Desired heating and cooling temperatures."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode

from .controller import COOL, HEAT
from .entity import ZoneEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    for zone in entry.runtime_data.zones.values():
        async_add_entities([Desired(zone, HEAT), Desired(zone, COOL)], config_subentry_id=zone.id)


class Desired(ZoneEntity, NumberEntity):
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_mode = NumberMode.BOX

    def __init__(self, zone, side: str) -> None:
        super().__init__(zone, f"desired_{side}", f"Desired {side}")
        self.side = side
        self._attr_icon = "mdi:fire" if side == HEAT else "mdi:snowflake"
        self._attr_native_min_value, self._attr_native_max_value = zone.controller.desired_range
        self._attr_native_step = 1.0 if zone.controller.fahrenheit else 0.5
        self._attr_native_unit_of_measurement = zone.controller.unit

    @property
    def native_value(self) -> float | None:
        return self.zone.state.desired.get(self.side)

    async def async_set_native_value(self, value: float) -> None:
        await self.zone.set_desired(self.side, value)
