"""A fake CGD1 that speaks the protocol over a fake BleakClient."""

from __future__ import annotations

import asyncio
import struct

from custom_components.qingping_clock import protocol as p


class _Char:
    def __init__(self, uuid: str, props: list[str]) -> None:
        self.uuid = uuid
        self.properties = props


class _Services:
    def __init__(self) -> None:
        self._chars = {
            p.AUTH_WRITE_UUID: _Char(p.AUTH_WRITE_UUID, ["write"]),
            p.AUTH_NOTIFY_UUID: _Char(p.AUTH_NOTIFY_UUID, ["notify"]),
            p.DATA_WRITE_UUID: _Char(p.DATA_WRITE_UUID, ["write"]),
            p.DATA_NOTIFY_UUID: _Char(p.DATA_NOTIFY_UUID, ["notify"]),
        }

    def get_characteristic(self, uuid):
        return self._chars.get(uuid)


def default_settings() -> bytearray:
    raw = bytearray(20)
    raw[0], raw[1] = 0x13, 0x02
    raw[2] = 3
    struct.pack_into("<H", raw, 3, 600)
    raw[5] = p.FLAG_ENGLISH
    raw[6] = 0  # UTC
    raw[7] = 10
    raw[8] = (8 << 4) | 2
    raw[9:13] = bytes([22, 0, 7, 0])
    raw[13] = 1
    raw[16:20] = p.RINGTONES["cuckoo"]
    return raw


class FakeClock:
    def __init__(self, address="AA:BB:CC:DD:EE:FF") -> None:
        self.address = address
        self.stored_token: bytes | None = None
        self.pairing_mode = False
        self.settings = default_settings()
        self.alarms: list[bytes] = [b"\xff" * 5] * 16
        self.alarms[0] = bytes([1, 7, 30, 0x1F, 1])
        self.time: int | None = None
        self.beeps = 0
        self.writes: list[bytes] = []
        self.connections = 0

    def make_client(self, *args, **kwargs) -> "FakeBleakClient":
        self.connections += 1
        return FakeBleakClient(self)


class FakeBleakClient:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.services = _Services()
        self.is_connected = True
        self._notify: dict[str, callable] = {}
        self._authed = False

    async def start_notify(self, uuid, cb):
        self._notify[uuid] = cb

    async def disconnect(self):
        self.is_connected = False

    def _send(self, uuid: str, data: bytes) -> None:
        cb = self._notify[uuid]
        asyncio.get_running_loop().call_soon(cb, None, bytearray(data))

    def _ack(self, uuid, cmd, status=0):
        self._send(uuid, bytes([0x04, 0xFF, cmd, 0x00, status]))

    async def write_gatt_char(self, char, data, response=True):
        c, data = self.clock, bytes(data)
        c.writes.append(data)
        A, D = p.AUTH_NOTIFY_UUID, p.DATA_NOTIFY_UUID
        if char.uuid == p.AUTH_WRITE_UUID:
            cmd = data[1]
            if cmd == p.CMD_AUTH_INIT:
                if not c.pairing_mode:
                    return self._ack(A, cmd, p.STATUS_BOND_MODE_REQUIRED)
                c.stored_token = data[2:18]
                return self._ack(A, cmd)
            if cmd == p.CMD_AUTH_CONFIRM:
                if c.stored_token is None:
                    return self._ack(A, cmd, p.STATUS_STORAGE)
                if c.stored_token != data[2:18]:
                    return self._ack(A, cmd, p.STATUS_AUTH_TOKEN)
                self._authed = True
                return self._ack(A, cmd)
            if cmd == p.CMD_TIME_SYNC:
                c.time = struct.unpack("<I", data[2:6])[0]
                return self._ack(A, cmd)
            if cmd == p.CMD_GET_FIRMWARE:
                return self._send(A, bytes([0x0B, 0x0D]) + b"1.0.1_0132")
            raise AssertionError(f"unexpected auth write {data.hex()}")
        assert self._authed, "data command before auth"
        if data[:2] == bytes([0x01, p.CMD_GET_SETTINGS]):
            return self._send(D, bytes(c.settings))
        if data[:2] == bytes([0x13, p.CMD_SET_SETTINGS]):
            c.settings = bytearray(data)
            c.settings[1] = 0x02
            return self._ack(D, p.CMD_SET_SETTINGS)
        if data[:2] == bytes([0x01, p.CMD_GET_ALARMS]):
            for base in range(0, 18, 3):
                pkt = bytes([0x11, 0x06, base])
                for i in range(base, base + 3):
                    pkt += c.alarms[i] if i < 16 else b"\xff" * 5
                self._send(D, pkt)
            return None
        if data[1] == p.CMD_SET_ALARM:
            c.alarms[data[2]] = data[3:8]
            return self._ack(D, p.CMD_SET_ALARM)
        if data[1] == p.CMD_PREVIEW_RINGTONE:
            c.beeps += 1
            return self._ack(D, p.CMD_PREVIEW_RINGTONE)
        raise AssertionError(f"unexpected data write {data.hex()}")
