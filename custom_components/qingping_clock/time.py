"""Time entities: night mode window and alarm times."""

from __future__ import annotations

from datetime import time as dt_time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import protocol as p
from .const import DEFAULT_ENABLED_ALARM_SLOTS
from .coordinator import CGD1ConfigEntry, CGD1Coordinator
from .entity import CGD1Entity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CGD1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[TimeEntity] = [
        NightTime(coordinator, "night_start"),
        NightTime(coordinator, "night_end"),
    ]
    entities += [AlarmTime(coordinator, slot) for slot in range(p.ALARM_SLOTS)]
    async_add_entities(entities)


class NightTime(CGD1Entity, TimeEntity):
    """Start/end of night mode. Shows the remembered window when night mode is off."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:weather-night"

    def __init__(self, coordinator: CGD1Coordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._is_start = key == "night_start"

    def _window(self) -> tuple[tuple[int, int], tuple[int, int]]:
        s = self.settings
        if s.night_mode_enabled:
            return s.night_start, s.night_end
        return self.coordinator.last_night_window

    @property
    def native_value(self) -> dt_time:
        h, m = self._window()[0 if self._is_start else 1]
        return dt_time(h, m)

    async def async_set_value(self, value: dt_time) -> None:
        start, end = self._window()
        new = (value.hour, value.minute)
        start, end = (new, end) if self._is_start else (start, new)
        enabled = self.settings.night_mode_enabled

        def mutate(s: p.Settings) -> None:
            if enabled:
                s.set_night_window(start, end)

        # When night mode is off we only remember the window; the switch applies it.
        self.coordinator.last_night_window = (start, end)
        if enabled:
            await self.coordinator.async_update_settings(mutate)
        else:
            self.async_write_ha_state()


class AlarmTime(CGD1Entity, TimeEntity):
    """Time of an alarm slot. Setting it on an empty slot creates a one-shot alarm."""

    _attr_icon = "mdi:alarm"

    def __init__(self, coordinator: CGD1Coordinator, slot: int) -> None:
        super().__init__(coordinator, f"alarm_{slot}_time")
        self._slot = slot
        self._attr_translation_key = "alarm_time"
        self._attr_translation_placeholders = {"number": str(slot + 1)}
        in_use = coordinator.data and coordinator.data.alarms.get(slot) is not None
        self._attr_entity_registry_enabled_default = bool(
            slot < DEFAULT_ENABLED_ALARM_SLOTS or in_use
        )

    @property
    def native_value(self) -> dt_time | None:
        alarm = self.coordinator.data.alarms.get(self._slot)
        return dt_time(alarm.hour, alarm.minute) if alarm else None

    async def async_set_value(self, value: dt_time) -> None:
        current = self.coordinator.data.alarms.get(self._slot)
        new = p.Alarm(
            enabled=current.enabled if current else True,
            hour=value.hour,
            minute=value.minute,
            days=current.days if current else 0,
            snooze=current.snooze if current else False,
        )
        await self.coordinator.async_set_alarm(self._slot, new)
