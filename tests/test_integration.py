"""End-to-end test inside Home Assistant with a simulated clock."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.qingping_clock import protocol as p
from custom_components.qingping_clock.const import CONF_TOKEN, DOMAIN

from .fake_clock import FakeClock

ADDR = "AA:BB:CC:DD:EE:FF"
TOKEN = bytes(range(16))
ADV = bytes.fromhex("880c" + "ffeeddccbbaa" + "0104e100f401" + "020155")


def _info():
    info = MagicMock()
    info.address = ADDR
    info.name = "Qingping Alarm Clock"
    info.rssi = -60
    info.service_data = {p.ADV_SERVICE_UUID: ADV}
    return info


@contextmanager
def _ble(clock: FakeClock):
    device = MagicMock(address=ADDR)
    device.name = "Qingping Alarm Clock"
    callbacks = []
    B = "homeassistant.components.bluetooth."
    with (
        patch(B + "async_discovered_service_info", return_value=[_info()]),
        patch(B + "async_ble_device_from_address", return_value=device),
        patch(B + "async_last_service_info", return_value=_info()),
        patch(B + "async_address_present", return_value=True),
        patch(
            B + "async_register_callback",
            side_effect=lambda hass, cb, *a: callbacks.append(cb) or (lambda: None),
        ),
        patch(
            "custom_components.qingping_clock.client.establish_connection",
            side_effect=lambda *a, **k: clock.make_client(),
        ),
    ):
        yield callbacks


@pytest.fixture
async def setup(hass: HomeAssistant):
    await hass.config.async_set_time_zone("Europe/Kiev")
    hass.config.components.add("bluetooth_adapters")
    clock = FakeClock(ADDR)
    clock.stored_token = TOKEN  # already paired
    with _ble(clock) as callbacks:
        yield hass, clock, callbacks


async def test_flow_and_entities(setup):
    hass, clock, callbacks = setup
    clock.stored_token = None
    clock.pairing_mode = True

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDR}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pair"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert result["data"][CONF_ADDRESS] == ADDR
    assert bytes.fromhex(result["data"][CONF_TOKEN]) == clock.stored_token
    await hass.async_block_till_done()

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is config_entries.ConfigEntryState.LOADED

    # time and timezone were synced (Kyiv = UTC+2 in December -> 120 min / 6 = 20)
    assert clock.time is not None
    assert clock.settings[6] == 20 and clock.settings[13] == 1

    ent_reg = er.async_get(hass)
    entities = {e.unique_id: e.entity_id for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id)}
    eid = lambda key: entities[f"{ADDR}_{key}"]  # noqa: E731

    print("\n".join(sorted(f"{e}" for e in entities.values())))

    assert hass.states.get(eid("temperature")).state == "22.5"
    assert hass.states.get(eid("humidity")).state == "50.0"
    assert hass.states.get(eid("battery")).state == "85"
    assert hass.states.get(eid("volume")).state == "3"
    assert hass.states.get(eid("ringtone")).state == "cuckoo"
    assert hass.states.get(eid("night_mode")).state == "on"
    assert hass.states.get(eid("night_start")).state == "22:00:00"
    a0 = hass.states.get(eid("alarm_0"))
    assert a0.state == "on" and a0.attributes["days"] == ["mon", "tue", "wed", "thu", "fri"]
    assert hass.states.get(eid("alarm_0_time")).state == "07:30:00"
    assert hass.states.get(eid("alarm_1")).state == "off"
    # unused high slots are disabled by default
    assert ent_reg.async_get(eid("alarm_9")).disabled_by is not None

    # --- settings writes
    await hass.services.async_call("number", "set_value", {"entity_id": eid("volume"), "value": 5}, blocking=True)
    assert clock.settings[2] == 5
    await hass.services.async_call("select", "select_option", {"entity_id": eid("ringtone"), "option": "forest_piano"}, blocking=True)
    assert bytes(clock.settings[16:20]) == p.RINGTONES["forest_piano"]
    await hass.services.async_call("number", "set_value", {"entity_id": eid("day_brightness"), "value": 50}, blocking=True)
    assert clock.settings[8] >> 4 == 5
    await hass.services.async_call("switch", "turn_off", {"entity_id": eid("night_mode")}, blocking=True)
    assert bytes(clock.settings[9:13]) == bytes([0, 0, 0, 1])
    assert hass.states.get(eid("night_mode")).state == "off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": eid("night_mode")}, blocking=True)
    assert bytes(clock.settings[9:13]) == bytes([22, 0, 7, 0])
    await hass.services.async_call("time", "set_value", {"entity_id": eid("night_end"), "time": "06:45:00"}, blocking=True)
    assert bytes(clock.settings[9:13]) == bytes([22, 0, 6, 45])
    await hass.services.async_call("switch", "turn_off", {"entity_id": eid("alarms_enabled")}, blocking=True)
    assert clock.settings[5] & p.FLAG_ALARMS_DISABLED

    # --- alarms
    await hass.services.async_call("switch", "turn_off", {"entity_id": eid("alarm_0")}, blocking=True)
    assert clock.alarms[0] == bytes([0, 7, 30, 0x1F, 1])
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("switch", "turn_on", {"entity_id": eid("alarm_1")}, blocking=True)
    await hass.services.async_call("time", "set_value", {"entity_id": eid("alarm_1_time"), "time": "08:00:00"}, blocking=True)
    assert clock.alarms[1] == bytes([1, 8, 0, 0, 0])
    await hass.services.async_call(
        DOMAIN, "set_alarm",
        {"entity_id": eid("alarm_2"), "time": "06:10:00", "days": ["sat", "sun"], "snooze": True},
        blocking=True,
    )
    assert clock.alarms[2] == bytes([1, 6, 10, 0x60, 1])
    assert hass.states.get(eid("alarm_2")).attributes["days"] == ["sat", "sun"]
    await hass.services.async_call(DOMAIN, "delete_alarm", {"entity_id": eid("alarm_2")}, blocking=True)
    assert clock.alarms[2] == b"\xff" * 5

    # --- buttons
    await hass.services.async_call("button", "press", {"entity_id": eid("test_sound")}, blocking=True)
    assert clock.beeps == 1

    # all those changes reused one connection (idle disconnect after 20 s)
    assert clock.connections == 2  # 1 for the pairing flow, 1 for the entry

    # --- passive advertisement update
    new = bytearray(ADV)
    new[10:12] = (231).to_bytes(2, "little")  # 23.1 C
    info = _info()
    info.service_data = {p.ADV_SERVICE_UUID: bytes(new)}
    callbacks[-1](info, None)
    await hass.async_block_till_done()
    assert hass.states.get(eid("temperature")).state == "23.1"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pairing_flow(setup):
    hass, clock, _ = setup
    clock.stored_token = None
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ADDRESS: ADDR})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "pairing_mode_required"}
    clock.pairing_mode = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert bytes.fromhex(result["data"][CONF_TOKEN]) == clock.stored_token
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(entry.entry_id)
