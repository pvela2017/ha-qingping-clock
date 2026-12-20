"""Buttons: sync time, test sound, refresh."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CGD1ConfigEntry, CGD1Coordinator
from .entity import CGD1Entity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CGD1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            SyncTimeButton(coordinator),
            TestSoundButton(coordinator),
            RefreshButton(coordinator),
        ]
    )


class SyncTimeButton(CGD1Entity, ButtonEntity):
    _attr_icon = "mdi:clock-check-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CGD1Coordinator) -> None:
        super().__init__(coordinator, "sync_time")

    async def async_press(self) -> None:
        await self.coordinator.async_sync_time()


class TestSoundButton(CGD1Entity, ButtonEntity):
    _attr_icon = "mdi:volume-source"

    def __init__(self, coordinator: CGD1Coordinator) -> None:
        super().__init__(coordinator, "test_sound")

    async def async_press(self) -> None:
        await self.coordinator.async_preview_ringtone()


class RefreshButton(CGD1Entity, ButtonEntity):
    _attr_icon = "mdi:refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: CGD1Coordinator) -> None:
        super().__init__(coordinator, "refresh")

    @property
    def available(self) -> bool:
        return True

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()
