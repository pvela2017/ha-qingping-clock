"""Base entity for the Qingping CGD1."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CGD1Coordinator


class CGD1Entity(CoordinatorEntity[CGD1Coordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: CGD1Coordinator, key: str) -> None:
        super().__init__(coordinator)
        address = coordinator.address
        self._attr_unique_id = f"{address}_{key}"
        self._attr_translation_key = key
        firmware = coordinator.data.firmware if coordinator.data else None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            manufacturer="Qingping",
            model="CGD1 Bluetooth Alarm Clock",
            model_id="CGD1",
            name=coordinator.config_entry.title,
            sw_version=firmware,
        )

    @property
    def settings(self):
        return self.coordinator.data.settings
