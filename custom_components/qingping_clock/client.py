"""Async BLE client for the Qingping CGD1 (bleak based, no HA imports)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import time

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from . import protocol as p

_LOGGER = logging.getLogger(__name__)

ACK_TIMEOUT = 10.0
ALARM_PACKET_GAP = 1.0


class CGD1Error(Exception):
    """Generic communication error."""


class PairingModeRequired(CGD1Error):
    """Top button must be held to provision a new token."""


class TokenRejected(CGD1Error):
    """Device rejected the stored token."""


class CGD1Client:
    """One authenticated BLE session with the clock."""

    def __init__(
        self,
        ble_device: BLEDevice,
        token: bytes,
        disconnected_callback: Callable[[], None] | None = None,
        ble_device_callback: Callable[[], BLEDevice] | None = None,
    ) -> None:
        self._ble_device = ble_device
        self._token = token
        self._disconnected_callback = disconnected_callback
        self._ble_device_callback = ble_device_callback
        self._client: BleakClient | None = None
        self._acks: dict[tuple[str, int], asyncio.Future[int]] = {}
        self._settings_future: asyncio.Future[p.Settings] | None = None
        self._firmware_future: asyncio.Future[str] | None = None
        self._alarm_buffer: dict[int, p.Alarm | None] = {}
        self._alarm_event = asyncio.Event()
        self._alarm_reading = False
        self.authenticated = False

    @property
    def is_connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    # ------------------------------------------------------------------ #
    # Connection
    # ------------------------------------------------------------------ #

    async def connect(self) -> None:
        def _on_disconnect(_client: BleakClient) -> None:
            _LOGGER.debug("%s: disconnected", self._ble_device.address)
            self.authenticated = False
            self._fail_pending(CGD1Error("disconnected"))
            if self._disconnected_callback:
                self._disconnected_callback()

        self._client = await establish_connection(
            BleakClientWithServiceCache,
            self._ble_device,
            self._ble_device.name or self._ble_device.address,
            disconnected_callback=_on_disconnect,
            ble_device_callback=self._ble_device_callback,
            max_attempts=3,
        )
        try:
            await self._client.start_notify(p.AUTH_NOTIFY_UUID, self._on_auth_notify)
            await self._client.start_notify(p.DATA_NOTIFY_UUID, self._on_data_notify)
        except Exception:
            await self.disconnect()
            raise

    async def disconnect(self) -> None:
        client, self._client = self._client, None
        self.authenticated = False
        if client is not None:
            try:
                await client.disconnect()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Error disconnecting: %s", err)

    def _fail_pending(self, err: Exception) -> None:
        futures: list[asyncio.Future] = list(self._acks.values())
        futures += [f for f in (self._settings_future, self._firmware_future) if f]
        for fut in futures:
            if not fut.done():
                fut.set_exception(err)
        self._acks.clear()
        self._alarm_event.set()

    # ------------------------------------------------------------------ #
    # Notifications
    # ------------------------------------------------------------------ #

    def _on_auth_notify(self, _char, data: bytearray) -> None:
        data = bytes(data)
        _LOGGER.debug("auth notify: %s", data.hex())
        if (ack := p.parse_ack(data)) is not None:
            self._resolve_ack("auth", ack)
            return
        if (fw := p.parse_firmware(data)) is not None and self._firmware_future:
            if not self._firmware_future.done():
                self._firmware_future.set_result(fw)

    def _on_data_notify(self, _char, data: bytearray) -> None:
        data = bytes(data)
        _LOGGER.debug("data notify: %s", data.hex())
        if (ack := p.parse_ack(data)) is not None:
            self._resolve_ack("data", ack)
            return
        if (parsed := p.parse_alarm_packet(data)) is not None:
            base, entries = parsed
            for i, alarm in enumerate(entries):
                self._alarm_buffer[base + i] = alarm
            self._alarm_event.set()
            return
        if (settings := p.Settings.parse(data)) is not None and self._settings_future:
            if not self._settings_future.done():
                self._settings_future.set_result(settings)

    def _resolve_ack(self, channel: str, ack: p.Ack) -> None:
        fut = self._acks.pop((channel, ack.command), None)
        if fut is not None and not fut.done():
            fut.set_result(ack.status)

    # ------------------------------------------------------------------ #
    # Low level
    # ------------------------------------------------------------------ #

    async def _write(self, uuid: str, payload: bytes) -> None:
        if not self.is_connected:
            raise CGD1Error("not connected")
        char = self._client.services.get_characteristic(uuid)
        if char is None:
            raise CGD1Error(f"characteristic {uuid} not found")
        response = "write" in char.properties
        _LOGGER.debug("write %s: %s", uuid[4:8], payload.hex())
        await self._client.write_gatt_char(char, payload, response=response)

    async def _command(
        self, channel: str, command: int, payload: bytes, check: bool = True
    ) -> int:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[int] = loop.create_future()
        self._acks[(channel, command)] = fut
        uuid = p.AUTH_WRITE_UUID if channel == "auth" else p.DATA_WRITE_UUID
        try:
            await self._write(uuid, payload)
            status = await asyncio.wait_for(fut, ACK_TIMEOUT)
        except asyncio.TimeoutError as err:
            raise CGD1Error(f"timeout waiting for ACK 0x{command:02x}") from err
        finally:
            self._acks.pop((channel, command), None)
        if check and status != p.STATUS_OK:
            raise p.ProtocolError(command, status)
        return status

    def _require_auth(self) -> None:
        if not self.authenticated:
            raise CGD1Error("not authenticated")

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    async def authenticate(self, provision: bool = False) -> None:
        """Authenticate the session. With provision=True, store the token first.

        Provisioning requires the clock to be in pairing mode (hold top button).
        """
        if provision:
            status = await self._command(
                "auth", p.CMD_AUTH_INIT, p.build_auth_init(self._token), check=False
            )
            if status == p.STATUS_BOND_MODE_REQUIRED:
                raise PairingModeRequired("hold the top button until BT icon blinks")
            if status != p.STATUS_OK:
                raise p.ProtocolError(p.CMD_AUTH_INIT, status)
        status = await self._command(
            "auth", p.CMD_AUTH_CONFIRM, p.build_auth_confirm(self._token), check=False
        )
        if status in (p.STATUS_AUTH_TOKEN, p.STATUS_STORAGE):
            raise TokenRejected(p.STATUS_TEXT.get(status, hex(status)))
        if status != p.STATUS_OK:
            raise p.ProtocolError(p.CMD_AUTH_CONFIRM, status)
        self.authenticated = True

    async def sync_time(self, timestamp: int | None = None) -> None:
        self._require_auth()
        ts = int(time.time()) if timestamp is None else timestamp
        await self._command("auth", p.CMD_TIME_SYNC, p.build_time_sync(ts))

    async def read_firmware(self) -> str:
        self._require_auth()
        self._firmware_future = asyncio.get_running_loop().create_future()
        try:
            await self._write(p.AUTH_WRITE_UUID, p.build_get_firmware())
            return await asyncio.wait_for(self._firmware_future, ACK_TIMEOUT)
        except asyncio.TimeoutError as err:
            raise CGD1Error("timeout reading firmware") from err
        finally:
            self._firmware_future = None

    async def read_settings(self) -> p.Settings:
        self._require_auth()
        self._settings_future = asyncio.get_running_loop().create_future()
        try:
            await self._write(p.DATA_WRITE_UUID, p.build_get_settings())
            return await asyncio.wait_for(self._settings_future, ACK_TIMEOUT)
        except asyncio.TimeoutError as err:
            raise CGD1Error("timeout reading settings") from err
        finally:
            self._settings_future = None

    async def write_settings(self, settings: p.Settings) -> None:
        self._require_auth()
        await self._command("data", p.CMD_SET_SETTINGS, settings.to_write_packet())

    async def read_alarms(self) -> dict[int, p.Alarm | None]:
        self._require_auth()
        self._alarm_buffer = {}
        self._alarm_event.clear()
        await self._write(p.DATA_WRITE_UUID, p.build_get_alarms())
        deadline = asyncio.get_running_loop().time() + ACK_TIMEOUT
        while max(self._alarm_buffer, default=-1) < p.ALARM_SLOTS - 1:
            # first packet may take a while; then packets arrive back to back
            gap = ACK_TIMEOUT if not self._alarm_buffer else ALARM_PACKET_GAP
            remaining = deadline - asyncio.get_running_loop().time()
            try:
                await asyncio.wait_for(self._alarm_event.wait(), min(gap, max(remaining, 0.1)))
            except asyncio.TimeoutError:
                break
            if not self.is_connected:
                raise CGD1Error("disconnected while reading alarms")
            self._alarm_event.clear()
        if not self._alarm_buffer:
            raise CGD1Error("no alarm data received")
        return {
            slot: self._alarm_buffer.get(slot) for slot in range(p.ALARM_SLOTS)
        }

    async def set_alarm(self, slot: int, alarm: p.Alarm | None) -> None:
        self._require_auth()
        await self._command("data", p.CMD_SET_ALARM, p.build_set_alarm(slot, alarm))

    async def preview_ringtone(self) -> None:
        self._require_auth()
        await self._command("data", p.CMD_PREVIEW_RINGTONE, p.build_preview_ringtone())

    async def preview_brightness(self, level: int) -> None:
        self._require_auth()
        await self._command(
            "data", p.CMD_PREVIEW_BRIGHTNESS, p.build_preview_brightness(level)
        )
