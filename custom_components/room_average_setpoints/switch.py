"""Switches: follow the room average, pause when sunny."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity

from .entity import ZoneEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    for zone in entry.runtime_data.zones.values():
        async_add_entities([UseAverage(zone), SunPause(zone)], config_subentry_id=zone.id)


class UseAverage(ZoneEntity, SwitchEntity):
    _attr_icon = "mdi:home-thermometer"

    def __init__(self, zone) -> None:
        super().__init__(zone, "enabled", "Use room average")

    @property
    def is_on(self) -> bool:
        return self.zone.state.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.zone.set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.zone.set_enabled(False)


class SunPause(ZoneEntity, SwitchEntity):
    _attr_icon = "mdi:weather-sunny-off"

    def __init__(self, zone) -> None:
        super().__init__(zone, "sun_pause", "Pause when sunny")

    @property
    def is_on(self) -> bool:
        return self.zone.state.sun_pause

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.zone.set_sun_pause(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.zone.set_sun_pause(False)
