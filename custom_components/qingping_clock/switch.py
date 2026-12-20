"""Switches: master alarm, night mode, and alarm on/off and snooze per slot."""

from __future__ import annotations

from datetime import time as dt_time
from typing import Any

import voluptuous as vol

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import protocol as p
from .const import (
    DEFAULT_ENABLED_ALARM_SLOTS,
    DOMAIN,
    SERVICE_DELETE_ALARM,
    SERVICE_SET_ALARM,
)
from .coordinator import CGD1ConfigEntry, CGD1Coordinator
from .entity import CGD1Entity

SET_ALARM_SCHEMA = {
    vol.Optional("time"): cv.time,
    vol.Optional("days"): vol.All(cv.ensure_list, [vol.In(p.WEEKDAYS)]),
    vol.Optional("snooze"): cv.boolean,
    vol.Optional("enabled"): cv.boolean,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CGD1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SwitchEntity] = [
        AlarmsMasterSwitch(coordinator),
        NightModeSwitch(coordinator),
    ]
    entities += [AlarmSwitch(coordinator, slot) for slot in range(p.ALARM_SLOTS)]
    entities += [AlarmSnoozeSwitch(coordinator, slot) for slot in range(p.ALARM_SLOTS)]
    async_add_entities(entities)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SET_ALARM, SET_ALARM_SCHEMA, "async_set_alarm"
    )
    platform.async_register_entity_service(
        SERVICE_DELETE_ALARM, {}, "async_delete_alarm"
    )


class AlarmsMasterSwitch(CGD1Entity, SwitchEntity):
    _attr_icon = "mdi:alarm-multiple"

    def __init__(self, coordinator: CGD1Coordinator) -> None:
        super().__init__(coordinator, "alarms_enabled")

    @property
    def is_on(self) -> bool:
        return self.settings.alarms_enabled

    async def _set(self, on: bool) -> None:
        def mutate(s: p.Settings) -> None:
            s.alarms_enabled = on

        await self.coordinator.async_update_settings(mutate)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class NightModeSwitch(CGD1Entity, SwitchEntity):
    _attr_icon = "mdi:weather-night"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CGD1Coordinator) -> None:
        super().__init__(coordinator, "night_mode")

    @property
    def is_on(self) -> bool:
        return self.settings.night_mode_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        start, end = self.coordinator.last_night_window

        def mutate(s: p.Settings) -> None:
            s.set_night_window(start, end)

        await self.coordinator.async_update_settings(mutate)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_update_settings(lambda s: s.disable_night_mode())


class AlarmSwitch(CGD1Entity, SwitchEntity):
    """One alarm slot (0-15). Off + no attributes when the slot is empty."""

    _attr_icon = "mdi:alarm"

    def __init__(self, coordinator: CGD1Coordinator, slot: int) -> None:
        super().__init__(coordinator, f"alarm_{slot}")
        self._slot = slot
        self._attr_translation_key = "alarm"
        self._attr_translation_placeholders = {"number": str(slot + 1)}
        in_use = coordinator.data and coordinator.data.alarms.get(slot) is not None
        self._attr_entity_registry_enabled_default = bool(
            slot < DEFAULT_ENABLED_ALARM_SLOTS or in_use
        )

    @property
    def _alarm(self) -> p.Alarm | None:
        return self.coordinator.data.alarms.get(self._slot)

    @property
    def is_on(self) -> bool:
        alarm = self._alarm
        return bool(alarm and alarm.enabled)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        alarm = self._alarm
        attrs: dict[str, Any] = {"slot": self._slot, "configured": alarm is not None}
        if alarm:
            attrs.update(
                time=f"{alarm.hour:02d}:{alarm.minute:02d}",
                days=alarm.day_list,
                repeat=bool(alarm.days),
                snooze=alarm.snooze,
            )
        return attrs

    async def _set_enabled(self, on: bool) -> None:
        if self._alarm is None and not on:
            return
        await self.coordinator.async_edit_alarm(self._slot, enabled=on)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_enabled(False)

    async def async_set_alarm(
        self,
        time: dt_time | None = None,
        days: list[str] | None = None,
        snooze: bool | None = None,
        enabled: bool | None = None,
    ) -> None:
        current = self._alarm
        if current is None and time is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="alarm_time_required"
            )
        new = p.Alarm(
            enabled=enabled if enabled is not None else (current.enabled if current else True),
            hour=time.hour if time else current.hour,
            minute=time.minute if time else current.minute,
            days=p.days_to_mask(days) if days is not None else (current.days if current else 0),
            snooze=snooze if snooze is not None else (current.snooze if current else False),
        )
        await self.coordinator.async_set_alarm(self._slot, new)

    async def async_delete_alarm(self) -> None:
        await self.coordinator.async_set_alarm(self._slot, None)


class AlarmSnoozeSwitch(CGD1Entity, SwitchEntity):
    """Snooze of an alarm slot."""

    _attr_icon = "mdi:alarm-snooze"

    def __init__(self, coordinator: CGD1Coordinator, slot: int) -> None:
        super().__init__(coordinator, f"alarm_{slot}_snooze")
        self._slot = slot
        self._attr_translation_key = "alarm_snooze"
        self._attr_translation_placeholders = {"number": str(slot + 1)}
        in_use = coordinator.data and coordinator.data.alarms.get(slot) is not None
        self._attr_entity_registry_enabled_default = bool(
            slot < DEFAULT_ENABLED_ALARM_SLOTS or in_use
        )

    @property
    def is_on(self) -> bool:
        alarm = self.coordinator.data.alarms.get(self._slot)
        return bool(alarm and alarm.snooze)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_edit_alarm(self._slot, snooze=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self.coordinator.data.alarms.get(self._slot) is None:
            return
        await self.coordinator.async_edit_alarm(self._slot, snooze=False)
