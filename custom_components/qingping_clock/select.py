"""Select entities: alarm sound, time format, temperature unit, language."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import protocol as p
from .coordinator import CGD1ConfigEntry
from .entity import CGD1Entity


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
    async_add_entities(CGD1Select(coordinator, d) for d in SELECTS)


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
