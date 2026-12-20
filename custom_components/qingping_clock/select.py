"""Select entities: alarm sound, time format, temperature unit, language, alarm repeat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import protocol as p
from .const import DEFAULT_ENABLED_ALARM_SLOTS
from .coordinator import CGD1ConfigEntry, CGD1Coordinator
from .entity import CGD1Entity

REPEAT_CUSTOM = "custom"
REPEAT_PRESETS: dict[str, int] = {
    "once": 0,
    "daily": p.days_to_mask(p.WEEKDAYS),
    "weekdays": p.days_to_mask(p.WEEKDAYS[:5]),
    "weekends": p.days_to_mask(p.WEEKDAYS[5:]),
}


def _set_ringtone(s: p.Settings, option: str) -> None:
    s.ringtone_signature = p.RINGTONES[option]


@dataclass(frozen=True, kw_only=True)
class CGD1SelectDescription(SelectEntityDescription):
    get_fn: Callable[[p.Settings], str | None]
    set_fn: Callable[[p.Settings, str], None]


SELECTS = (
    CGD1SelectDescription(
        key="ringtone",
        icon="mdi:music-note",
        options=list(p.RINGTONES),
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: s.ringtone,
        set_fn=_set_ringtone,
    ),
    CGD1SelectDescription(
        key="time_format",
        icon="mdi:clock-digital",
        options=["24h", "12h"],
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: "12h" if s.time_12h else "24h",
        set_fn=lambda s, o: setattr(s, "time_12h", o == "12h"),
    ),
    CGD1SelectDescription(
        key="temperature_unit",
        icon="mdi:thermometer",
        options=["celsius", "fahrenheit"],
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: "fahrenheit" if s.fahrenheit else "celsius",
        set_fn=lambda s, o: setattr(s, "fahrenheit", o == "fahrenheit"),
    ),
    CGD1SelectDescription(
        key="language",
        icon="mdi:translate",
        options=["english", "chinese"],
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: "english" if s.english else "chinese",
        set_fn=lambda s, o: setattr(s, "english", o == "english"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CGD1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SelectEntity] = [CGD1Select(coordinator, d) for d in SELECTS]
    entities += [AlarmRepeatSelect(coordinator, slot) for slot in range(p.ALARM_SLOTS)]
    async_add_entities(entities)


class CGD1Select(CGD1Entity, SelectEntity):
    entity_description: CGD1SelectDescription

    def __init__(self, coordinator, description: CGD1SelectDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str | None:
        return self.entity_description.get_fn(self.settings)

    async def async_select_option(self, option: str) -> None:
        set_fn = self.entity_description.set_fn
        await self.coordinator.async_update_settings(lambda s: set_fn(s, option))


class AlarmRepeatSelect(CGD1Entity, SelectEntity):
    """Repeat days of an alarm slot, as presets."""

    _attr_icon = "mdi:calendar-sync"

    def __init__(self, coordinator: CGD1Coordinator, slot: int) -> None:
        super().__init__(coordinator, f"alarm_{slot}_repeat")
        self._slot = slot
        self._attr_translation_key = "alarm_repeat"
        self._attr_translation_placeholders = {"number": str(slot + 1)}
        in_use = coordinator.data and coordinator.data.alarms.get(slot) is not None
        self._attr_entity_registry_enabled_default = bool(
            slot < DEFAULT_ENABLED_ALARM_SLOTS or in_use
        )

    @property
    def _alarm(self) -> p.Alarm | None:
        return self.coordinator.data.alarms.get(self._slot)

    @property
    def options(self) -> list[str]:
        """Offer "custom" only while the alarm uses days no preset covers."""
        options = list(REPEAT_PRESETS)
        if self.current_option == REPEAT_CUSTOM:
            options.append(REPEAT_CUSTOM)
        return options

    @property
    def current_option(self) -> str | None:
        if (alarm := self._alarm) is None:
            return None
        for option, mask in REPEAT_PRESETS.items():
            if alarm.days & 0x7F == mask:
                return option
        return REPEAT_CUSTOM

    async def async_select_option(self, option: str) -> None:
        if option == REPEAT_CUSTOM:
            return  # already custom: keep its days
        await self.coordinator.async_edit_alarm(
            self._slot, days=REPEAT_PRESETS[option]
        )
