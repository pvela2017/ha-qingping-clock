"""Protocol and BLE client tests (no Home Assistant needed)."""

from unittest.mock import MagicMock, patch

import pytest

from custom_components.qingping_clock import protocol as p
from custom_components.qingping_clock.client import (
    CGD1Client,
    PairingModeRequired,
    TokenRejected,
)

from .fake_clock import FakeClock, default_settings

TOKEN = bytes(range(16))


def test_settings_roundtrip():
    s = p.Settings.parse(bytes(default_settings()))
    assert s.volume == 3
    assert s.sound_duration == 600
    assert s.english and not s.time_12h and not s.fahrenheit
    assert s.alarms_enabled
    assert s.day_brightness == 80 and s.night_brightness == 20
    assert s.night_mode_enabled and s.night_start == (22, 0)
    assert s.ringtone == "cuckoo"
    s.tz_offset_minutes = 120
    assert s.raw[6] == 20 and s.raw[13] == 1
    s.tz_offset_minutes = -330
    assert s.tz_offset_minutes == -330
    s.disable_night_mode()
    assert not s.night_mode_enabled and s.raw[14] == 1
    s.alarms_enabled = False
    assert s.raw[5] & p.FLAG_ALARMS_DISABLED
    pkt = s.to_write_packet()
    assert pkt[:2] == b"\x13\x01" and len(pkt) == 20


def test_alarm_and_ack_and_adv():
    assert p.build_set_alarm(2, p.Alarm(True, 7, 5, p.days_to_mask(["mon", "sun"]), False)) == bytes(
        [0x07, 0x05, 2, 1, 7, 5, 0x41, 0]
    )
    assert p.build_set_alarm(3, None) == bytes([0x07, 0x05, 3]) + b"\xff" * 5
    base, entries = p.parse_alarm_packet(bytes([0x11, 0x06, 3, 1, 6, 0, 0, 0]) + b"\xff" * 10)
    assert base == 3 and entries[0].hour == 6 and entries[1] is None
    assert p.parse_ack(bytes.fromhex("04ff010006")) == p.Ack(1, 6)
    assert p.parse_firmware(bytes([0x0B, 0x0D]) + b"1.0.1_0132") == "1.0.1_0132"
    adv = bytes.fromhex("880c" + "ffeeddccbbaa" + "0104e100f401" + "020155")
    parsed = p.parse_advertisement(adv)
    assert parsed == p.Advertisement(22.5, 50.0, 85)
    assert p.parse_advertisement(bytes.fromhex("090c") + adv[2:]) is None  # aes flag


async def _client(clock: FakeClock) -> CGD1Client:
    dev = MagicMock(address=clock.address)
    dev.name = "CGD1"
    with patch(
        "custom_components.qingping_clock.client.establish_connection",
        side_effect=lambda *a, **k: clock.make_client(),
    ):
        c = CGD1Client(dev, TOKEN)
        await c.connect()
    return c


async def test_pairing_flow():
    clock = FakeClock()
    c = await _client(clock)
    with pytest.raises(PairingModeRequired):
        await c.authenticate(provision=True)
    clock.pairing_mode = True
    await c.authenticate(provision=True)
    assert clock.stored_token == TOKEN
    await c.sync_time(1_700_000_000)
    assert clock.time == 1_700_000_000
    assert await c.read_firmware() == "1.0.1_0132"


async def test_token_rejected():
    clock = FakeClock()
    clock.stored_token = b"\x01" * 16
    c = await _client(clock)
    with pytest.raises(TokenRejected):
        await c.authenticate()


async def test_settings_and_alarms():
    clock = FakeClock()
    clock.stored_token = TOKEN
    c = await _client(clock)
    await c.authenticate()
    s = await c.read_settings()
    s.volume = 5
    s.ringtone_signature = p.RINGTONES["beep"]
    await c.write_settings(s)
    assert clock.settings[2] == 5 and bytes(clock.settings[16:20]) == p.RINGTONES["beep"]
    alarms = await c.read_alarms()
    assert len(alarms) == 16
    assert alarms[0] == p.Alarm(True, 7, 30, 0x1F, True)
    assert alarms[0].day_list == ["mon", "tue", "wed", "thu", "fri"]
    assert all(a is None for slot, a in alarms.items() if slot)
    await c.set_alarm(5, p.Alarm(True, 9, 15, 0, False))
    assert clock.alarms[5] == bytes([1, 9, 15, 0, 0])
    await c.preview_ringtone()
    assert clock.beeps == 1
