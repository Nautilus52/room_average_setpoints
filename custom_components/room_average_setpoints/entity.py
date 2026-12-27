"""Base entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME
from .controller import Controller, Zone


class ControllerEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, controller: Controller, key: str, name: str) -> None:
        self.controller = controller
        self._attr_name = name
        self._attr_unique_id = f"{controller.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, controller.entry.entry_id)}, name=NAME,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.controller.async_add_listener(self.async_write_ha_state))


class ZoneEntity(ControllerEntity):
    def __init__(self, zone: Zone, key: str, name: str) -> None:
        super().__init__(zone.controller, f"{zone.id}_{key}", name)
        self.zone = zone
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, zone.id)}, name=f"{zone.name} room average",
            entry_type=DeviceEntryType.SERVICE,
        )
