"""Connection manager + data coordinator for the Qingping CGD1."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
import logging
from typing import Any, TypeVar

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import protocol as p
from .client import CGD1Client, CGD1Error, TokenRejected
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_SYNC_TIMEZONE,
    CONF_TOKEN,
    DEFAULT_NIGHT_WINDOW,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SYNC_TIMEZONE,
    DISCONNECT_DELAY,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass
class CGD1Data:
    settings: p.Settings
    alarms: dict[int, p.Alarm | None]
    firmware: str | None = None


@dataclass
class SensorState:
    temperature: float | None = None
    humidity: float | None = None
    battery: int | None = None
    rssi: int | None = None
    extra: dict = field(default_factory=dict)


type CGD1ConfigEntry = ConfigEntry[CGD1Coordinator]


def ha_utc_offset_minutes() -> int:
    offset = dt_util.now().utcoffset()
    return int(offset.total_seconds() // 60) if offset else 0


class CGD1Coordinator(DataUpdateCoordinator[CGD1Data]):
    """Polls settings/alarms over GATT, receives sensor data passively."""

    config_entry: CGD1ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: CGD1ConfigEntry) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.unique_id}",
            update_interval=timedelta(minutes=minutes),
        )
        self.address: str = entry.unique_id  # type: ignore[assignment]
        self._token = bytes.fromhex(entry.data[CONF_TOKEN])
        self._sync_tz: bool = entry.options.get(CONF_SYNC_TIMEZONE, DEFAULT_SYNC_TIMEZONE)
        self._lock = asyncio.Lock()
        self._client: CGD1Client | None = None
        self._disconnect_timer: asyncio.TimerHandle | None = None
        self._unsub_adv: CALLBACK_TYPE | None = None
        self.sensors = SensorState()
        self.last_night_window = DEFAULT_NIGHT_WINDOW

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #

    @callback
    def async_start(self) -> None:
        self._unsub_adv = bluetooth.async_register_callback(
            self.hass,
            self._async_on_advertisement,
            bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=False),
            bluetooth.BluetoothScanningMode.PASSIVE,
        )
        if (info := bluetooth.async_last_service_info(self.hass, self.address, False)):
            self._async_on_advertisement(info, bluetooth.BluetoothChange.ADVERTISEMENT)

    async def async_shutdown(self) -> None:
        if self._unsub_adv:
            self._unsub_adv()
            self._unsub_adv = None
        self._cancel_disconnect_timer()
        async with self._lock:
            await self._disconnect()
        await super().async_shutdown()

    @callback
    def _async_on_advertisement(
        self, info: bluetooth.BluetoothServiceInfoBleak, _change: bluetooth.BluetoothChange
    ) -> None:
        data = info.service_data.get(p.ADV_SERVICE_UUID)
        if data is None or (adv := p.parse_advertisement(data)) is None:
            return
        self.sensors.temperature = adv.temperature
        self.sensors.humidity = adv.humidity
        if adv.battery is not None:
            self.sensors.battery = adv.battery
        self.sensors.rssi = info.rssi
        self.async_update_listeners()

    @property
    def sensors_available(self) -> bool:
        return (
            self.sensors.temperature is not None
            and bluetooth.async_address_present(self.hass, self.address, False)
        )

    # ------------------------------------------------------------------ #
    # Connection handling
    # ------------------------------------------------------------------ #

    def _cancel_disconnect_timer(self) -> None:
        if self._disconnect_timer:
            self._disconnect_timer.cancel()
            self._disconnect_timer = None

    def _schedule_disconnect(self) -> None:
        self._cancel_disconnect_timer()
        self._disconnect_timer = self.hass.loop.call_later(
            DISCONNECT_DELAY,
            lambda: self.hass.async_create_background_task(
                self._timed_disconnect(), f"{DOMAIN}_disconnect"
            ),
        )

    async def _timed_disconnect(self) -> None:
        async with self._lock:
            await self._disconnect()

    async def _disconnect(self) -> None:
        client, self._client = self._client, None
        if client:
            await client.disconnect()

    def _ble_device(self):
        device = bluetooth.async_ble_device_from_address(self.hass, self.address, True)
        if device is None:
            raise CGD1Error(
                f"{self.address} not reachable by any connectable Bluetooth adapter/proxy"
            )
        return device

    async def _ensure_client(self) -> CGD1Client:
        if self._client and self._client.is_connected and self._client.authenticated:
            return self._client
        await self._disconnect()
        client = CGD1Client(
            self._ble_device(),
            self._token,
            ble_device_callback=self._ble_device,
        )
        await client.connect()
        try:
            await client.authenticate()
            await client.sync_time()
        except Exception:
            await client.disconnect()
            raise
        self._client = client
        return client

    async def _fix_timezone(self, client: CGD1Client, settings: p.Settings) -> p.Settings:
        wanted = ha_utc_offset_minutes()
        if abs(settings.tz_offset_minutes - wanted) >= 6:
            _LOGGER.debug(
                "Updating clock timezone %s -> %s min", settings.tz_offset_minutes, wanted
            )
            settings = settings.copy()
            settings.tz_offset_minutes = wanted
            await client.write_settings(settings)
        return settings

    async def _run(self, func: Callable[[CGD1Client], Awaitable[T]]) -> T:
        """Run func with an authenticated client, serialised."""
        async with self._lock:
            self._cancel_disconnect_timer()
            try:
                client = await self._ensure_client()
                return await func(client)
            except Exception:
                await self._disconnect()
                raise
            finally:
                self._schedule_disconnect()

    async def async_execute(self, func: Callable[[CGD1Client], Awaitable[T]]) -> T:
        """Run a command from an entity, translating errors for the UI."""
        try:
            return await self._run(func)
        except TokenRejected as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(f"Token rejected by the clock: {err}") from err
        except (CGD1Error, p.ProtocolError, TimeoutError) as err:
            raise HomeAssistantError(f"Communication with clock failed: {err}") from err
        except Exception as err:  # bleak errors
            raise HomeAssistantError(f"Bluetooth error: {err}") from err

    # ------------------------------------------------------------------ #
    # Polling
    # ------------------------------------------------------------------ #

    async def _async_update_data(self) -> CGD1Data:
        firmware = self.data.firmware if self.data else None

        async def _fetch(client: CGD1Client) -> CGD1Data:
            settings = await client.read_settings()
            if self._sync_tz:
                settings = await self._fix_timezone(client, settings)
            alarms = await client.read_alarms()
            fw = firmware
            if fw is None:
                try:
                    fw = await client.read_firmware()
                except CGD1Error as err:
                    _LOGGER.debug("Could not read firmware: %s", err)
            return CGD1Data(settings, alarms, fw)

        try:
            data = await self._run(_fetch)
        except TokenRejected as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"{type(err).__name__}: {err}") from err
        self._remember_night_window(data.settings)
        return data

    def _remember_night_window(self, settings: p.Settings) -> None:
        if settings.night_mode_enabled:
            self.last_night_window = (settings.night_start, settings.night_end)

    # ------------------------------------------------------------------ #
    # Commands used by entities
    # ------------------------------------------------------------------ #

    async def async_update_settings(self, mutate: Callable[[p.Settings], None]) -> None:
        """Read fresh settings, apply mutate(), write back."""

        async def _do(client: CGD1Client) -> p.Settings:
            settings = await client.read_settings()
            mutate(settings)
            if self._sync_tz:
                settings.tz_offset_minutes = ha_utc_offset_minutes()
            await client.write_settings(settings)
            return settings

        settings = await self.async_execute(_do)
        self._remember_night_window(settings)
        if self.data:
            self.data.settings = settings
            self.async_set_updated_data(self.data)

    async def async_set_alarm(self, slot: int, alarm: p.Alarm | None) -> None:
        async def _do(client: CGD1Client) -> None:
            await client.set_alarm(slot, alarm)

        await self.async_execute(_do)
        if self.data:
            self.data.alarms[slot] = alarm
            self.async_set_updated_data(self.data)

    async def async_edit_alarm(self, slot: int, **changes: Any) -> None:
        """Change some fields of an existing alarm, keeping the rest.

        The alarm is read once the connection lock is held, so quick successive
        edits build on each other instead of overwriting one another.
        """
        if self.data.alarms.get(slot) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="alarm_slot_empty"
            )

        async def _do(client: CGD1Client) -> None:
            current = self.data.alarms.get(slot)
            if current is None:
                raise CGD1Error("alarm was deleted")
            new = replace(current, **changes)
            await client.set_alarm(slot, new)
            self.data.alarms[slot] = new

        await self.async_execute(_do)
        self.async_set_updated_data(self.data)

    async def async_sync_time(self) -> None:
        async def _do(client: CGD1Client) -> None:
            await client.sync_time()
            if self._sync_tz:
                await self._fix_timezone(client, await client.read_settings())

        await self.async_execute(_do)

    async def async_preview_ringtone(self) -> None:
        async def _do(client: CGD1Client) -> None:
            await client.preview_ringtone()

        await self.async_execute(_do)
