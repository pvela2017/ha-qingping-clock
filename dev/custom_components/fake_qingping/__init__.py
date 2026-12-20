"""Development only: adds a simulated CGD1 to the qingping_clock integration.

Only names inside qingping_clock's own modules are replaced, so Home Assistant's
Bluetooth stack and every other integration keep working normally.
"""

from __future__ import annotations

from datetime import timedelta
import logging
import math
import struct
import time
from types import SimpleNamespace

import voluptuous as vol

from custom_components import qingping_clock
from custom_components.qingping_clock import client, config_flow, coordinator
from custom_components.qingping_clock import protocol as p
from custom_components.qingping_clock.const import CONF_TOKEN
from custom_components.qingping_clock.const import DOMAIN as CLOCK_DOMAIN
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from .fake_clock import FakeClock

_LOGGER = logging.getLogger(__name__)

DOMAIN = "fake_qingping"
ADDRESS = "AA:BB:CC:DD:EE:FF"
NAME = "Qingping Alarm Clock"
ADV_INTERVAL = timedelta(seconds=10)

CONFIG_SCHEMA = vol.Schema({DOMAIN: vol.Any(None, {})}, extra=vol.ALLOW_EXTRA)


def _service_info() -> SimpleNamespace:
    """Build an advertisement whose readings drift slowly."""
    wave = math.sin(time.time() / 120)
    data = (
        bytes.fromhex("880c")
        + bytes.fromhex(ADDRESS.replace(":", ""))[::-1]
        + bytes.fromhex("0104")
        + struct.pack("<hH", round(225 + 15 * wave), round(500 - 50 * wave))
        + bytes([0x02, 0x01, 85])
    )
    return SimpleNamespace(
        address=ADDRESS,
        name=NAME,
        rssi=round(-60 + 5 * wave),
        service_data={p.ADV_SERVICE_UUID: data},
    )


class _FakeBluetooth:
    """The bluetooth module, plus one simulated clock."""

    def __init__(self) -> None:
        self._callbacks: list = []

    def __getattr__(self, name: str):
        return getattr(bluetooth, name)

    @callback
    def advertise(self, _now=None) -> None:
        for cb in list(self._callbacks):
            cb(_service_info(), bluetooth.BluetoothChange.ADVERTISEMENT)

    def async_discovered_service_info(self, hass, connectable=True):
        real = bluetooth.async_discovered_service_info(hass, connectable)
        return [*real, _service_info()]

    def async_ble_device_from_address(self, hass, address, connectable=True):
        if address == ADDRESS:
            return SimpleNamespace(address=ADDRESS, name=NAME)
        return bluetooth.async_ble_device_from_address(hass, address, connectable)

    def async_last_service_info(self, hass, address, connectable=True):
        if address == ADDRESS:
            return _service_info()
        return bluetooth.async_last_service_info(hass, address, connectable)

    def async_address_present(self, hass, address, connectable=True):
        if address == ADDRESS:
            return True
        return bluetooth.async_address_present(hass, address, connectable)

    def async_register_callback(self, hass, cb, matcher, mode):
        if not matcher or matcher.get("address") != ADDRESS:
            return bluetooth.async_register_callback(hass, cb, matcher, mode)
        self._callbacks.append(cb)
        return lambda: self._callbacks.remove(cb)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Make the simulated clock visible to qingping_clock."""
    clock = FakeClock(ADDRESS)
    clock.pairing_mode = True  # no physical button to hold
    real_connect = client.establish_connection

    async def _connect(client_class, device, *args, **kwargs):
        if device.address != ADDRESS:
            return await real_connect(client_class, device, *args, **kwargs)
        if clock.stored_token is None:
            # The simulated clock forgets its token when Home Assistant restarts.
            entry = hass.config_entries.async_entry_for_domain_unique_id(
                CLOCK_DOMAIN, ADDRESS
            )
            if entry:
                clock.stored_token = bytes.fromhex(entry.data[CONF_TOKEN])
        return clock.make_client()

    fake = _FakeBluetooth()
    for module in (qingping_clock, config_flow, coordinator):
        module.bluetooth = fake
    client.establish_connection = _connect

    async_track_time_interval(
        hass, fake.advertise, ADV_INTERVAL, cancel_on_shutdown=True
    )
    _LOGGER.warning("Simulated Qingping CGD1 active at %s", ADDRESS)
    return True
