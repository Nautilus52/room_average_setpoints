"""Sun heating the house."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity

from .entity import ControllerEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([SunHeating(entry.runtime_data)])


class SunHeating(ControllerEntity, BinarySensorEntity):
    _attr_icon = "mdi:sun-thermometer"

    def __init__(self, controller) -> None:
        super().__init__(controller, "sun", "Sun heating the house")

    @property
    def is_on(self) -> bool:
        return self.controller.sunny
