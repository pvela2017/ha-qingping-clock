"""Number entities for clock settings."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import protocol as p
from .coordinator import CGD1ConfigEntry
from .entity import CGD1Entity


@dataclass(frozen=True, kw_only=True)
class CGD1NumberDescription(NumberEntityDescription):
    get_fn: Callable[[p.Settings], int]
    set_fn: Callable[[p.Settings, int], None]


def _setter(attr: str) -> Callable[[p.Settings, int], None]:
    return lambda s, v: setattr(s, attr, int(v))


NUMBERS = (
    CGD1NumberDescription(
        key="volume",
        icon="mdi:volume-high",
        native_min_value=1,
        native_max_value=5,
        native_step=1,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: s.volume,
        set_fn=_setter("volume"),
    ),
    CGD1NumberDescription(
        key="day_brightness",
        icon="mdi:brightness-7",
        native_min_value=0,
        native_max_value=100,
        native_step=10,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: s.day_brightness,
        set_fn=_setter("day_brightness"),
    ),
    CGD1NumberDescription(
        key="night_brightness",
        icon="mdi:brightness-4",
        native_min_value=0,
        native_max_value=100,
        native_step=10,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: s.night_brightness,
        set_fn=_setter("night_brightness"),
    ),
    CGD1NumberDescription(
        key="backlight_duration",
        icon="mdi:timer-outline",
        native_min_value=0,
        native_max_value=255,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: s.backlight_duration,
        set_fn=_setter("backlight_duration"),
    ),
    CGD1NumberDescription(
        key="alarm_duration",
        icon="mdi:timer-music-outline",
        native_min_value=p.SOUND_DURATION_MIN,
        native_max_value=p.SOUND_DURATION_MAX,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        get_fn=lambda s: s.sound_duration,
        set_fn=_setter("sound_duration"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CGD1ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(CGD1Number(coordinator, d) for d in NUMBERS)


class CGD1Number(CGD1Entity, NumberEntity):
    entity_description: CGD1NumberDescription

    def __init__(self, coordinator, description: CGD1NumberDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int:
        return self.entity_description.get_fn(self.settings)

    async def async_set_native_value(self, value: float) -> None:
        set_fn = self.entity_description.set_fn
        await self.coordinator.async_update_settings(lambda s: set_fn(s, int(value)))
