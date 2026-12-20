"""Qingping CGD1 BLE protocol (pure Python, no Home Assistant imports).

Based on the reverse-engineered protocol documented by the clOwOck project:
https://github.com/MrBoombastic/clOwOck
"""

from __future__ import annotations

from dataclasses import dataclass, field
import struct

# GATT
SERVICE_UUID = "22210000-554a-4546-5542-46534450464d"
AUTH_WRITE_UUID = "00000001-0000-1000-8000-00805f9b34fb"
AUTH_NOTIFY_UUID = "00000002-0000-1000-8000-00805f9b34fb"
DATA_WRITE_UUID = "0000000b-0000-1000-8000-00805f9b34fb"
DATA_NOTIFY_UUID = "0000000c-0000-1000-8000-00805f9b34fb"
SENSOR_NOTIFY_UUID = "00000100-0000-1000-8000-00805f9b34fb"

# Passive advertisement service data
ADV_SERVICE_UUID = "0000fdcd-0000-1000-8000-00805f9b34fb"
ADV_MODEL_ID_CGD1 = 0x0C

# Commands
CMD_AUTH_INIT = 0x01
CMD_AUTH_CONFIRM = 0x02
CMD_TIME_SYNC = 0x09
CMD_GET_FIRMWARE = 0x0D
CMD_SET_SETTINGS = 0x01
CMD_GET_SETTINGS = 0x02
CMD_PREVIEW_BRIGHTNESS = 0x03
CMD_PREVIEW_RINGTONE = 0x04
CMD_SET_ALARM = 0x05
CMD_GET_ALARMS = 0x06

# Status codes
STATUS_OK = 0x00
STATUS_AUTH_TOKEN = 0x01
STATUS_INVALID_STATE = 0x02
STATUS_PARAM = 0x04
STATUS_INVALID_LENGTH = 0x05
STATUS_BOND_MODE_REQUIRED = 0x06
STATUS_FLASH_WRITE = 0x07
STATUS_STORAGE = 0x08

STATUS_TEXT = {
    STATUS_OK: "ok",
    STATUS_AUTH_TOKEN: "token rejected",
    STATUS_INVALID_STATE: "invalid state",
    STATUS_PARAM: "parameter error",
    STATUS_INVALID_LENGTH: "invalid length",
    STATUS_BOND_MODE_REQUIRED: "pairing mode required",
    STATUS_FLASH_WRITE: "flash write failure",
    STATUS_STORAGE: "not bonded / storage error",
}

ALARM_SLOTS = 16
ALARM_ENTRY_LEN = 5

# Settings packet layout
SETTINGS_LEN = 20
IDX_VOLUME = 2
IDX_SOUND_DURATION = 3
IDX_FLAGS = 5
IDX_TZ_OFFSET = 6
IDX_BACKLIGHT = 7
IDX_BRIGHTNESS = 8
IDX_NIGHT_START_H = 9
IDX_NIGHT_START_M = 10
IDX_NIGHT_END_H = 11
IDX_NIGHT_END_M = 12
IDX_TZ_SIGN = 13
IDX_NIGHT_DISABLED = 14
IDX_RINGTONE = 16

FLAG_ENGLISH = 0x01
FLAG_12H = 0x02
FLAG_FAHRENHEIT = 0x04
FLAG_MANUAL_TIME = 0x08
FLAG_ALARMS_DISABLED = 0x10

SOUND_DURATION_MIN = 1
SOUND_DURATION_MAX = 5999

RINGTONES: dict[str, bytes] = {
    "beep": bytes.fromhex("fdc366a5"),
    "digital_ringtone": bytes.fromhex("0961bb77"),
    "digital_ringtone_2": bytes.fromhex("ba2c2c8c"),
    "cuckoo": bytes.fromhex("ea2d4c02"),
    "telephone": bytes.fromhex("791bacb3"),
    "exotic_guitar": bytes.fromhex("1d019fd6"),
    "lively_piano": bytes.fromhex("6e70b659"),
    "story_piano": bytes.fromhex("8f004886"),
    "forest_piano": bytes.fromhex("26522519"),
    "custom_1": bytes.fromhex("deaddead"),
    "custom_2": bytes.fromhex("beefbeef"),
}

# Bitmask for repeat days
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def days_to_mask(days: list[str] | tuple[str, ...] | set[str]) -> int:
    mask = 0
    for day in days:
        mask |= 1 << WEEKDAYS.index(day)
    return mask


def mask_to_days(mask: int) -> list[str]:
    return [day for i, day in enumerate(WEEKDAYS) if mask & (1 << i)]


class ProtocolError(Exception):
    """Device returned an error status."""

    def __init__(self, command: int, status: int) -> None:
        self.command = command
        self.status = status
        super().__init__(
            f"command 0x{command:02x} failed: 0x{status:02x} "
            f"({STATUS_TEXT.get(status, 'unknown')})"
        )


# --------------------------------------------------------------------------- #
# Packets
# --------------------------------------------------------------------------- #


def build_auth_init(token: bytes) -> bytes:
    _check_token(token)
    return bytes([0x11, CMD_AUTH_INIT]) + token


def build_auth_confirm(token: bytes) -> bytes:
    _check_token(token)
    return bytes([0x11, CMD_AUTH_CONFIRM]) + token


def build_time_sync(timestamp: int) -> bytes:
    return bytes([0x05, CMD_TIME_SYNC]) + struct.pack("<I", timestamp & 0xFFFFFFFF)


def build_get_firmware() -> bytes:
    return bytes([0x01, CMD_GET_FIRMWARE])


def build_get_settings() -> bytes:
    return bytes([0x01, CMD_GET_SETTINGS])


def build_get_alarms() -> bytes:
    return bytes([0x01, CMD_GET_ALARMS])


def build_preview_ringtone() -> bytes:
    return bytes([0x01, CMD_PREVIEW_RINGTONE])


def build_preview_brightness(level: int) -> bytes:
    """level: 0-10 (brightness / 10)."""
    return bytes([0x02, CMD_PREVIEW_BRIGHTNESS, max(0, min(10, level))])


def build_set_alarm(slot: int, alarm: Alarm | None) -> bytes:
    if not 0 <= slot < ALARM_SLOTS:
        raise ValueError(f"alarm slot must be 0-{ALARM_SLOTS - 1}")
    entry = b"\xff" * ALARM_ENTRY_LEN if alarm is None else alarm.to_entry()
    return bytes([0x07, CMD_SET_ALARM, slot]) + entry


def _check_token(token: bytes) -> None:
    if len(token) != 16:
        raise ValueError("token must be 16 bytes")


@dataclass(frozen=True)
class Ack:
    command: int
    status: int


def parse_ack(data: bytes) -> Ack | None:
    """Parse `04 ff [cmd] 00 [status]`."""
    if len(data) < 4 or data[0] != 0x04 or data[1] != 0xFF:
        return None
    if len(data) >= 5:
        return Ack(data[2], data[4])
    return Ack(data[2], data[3])


def parse_firmware(data: bytes) -> str | None:
    """Parse `[len] 0d [ascii]` sent on the auth notify characteristic."""
    if len(data) < 3 or data[1] != CMD_GET_FIRMWARE or data[0] == 0x04:
        return None
    end = min(len(data), 1 + data[0])
    return data[2:end].decode("ascii", errors="ignore").strip("\x00 ").strip()


# --------------------------------------------------------------------------- #
# Alarms
# --------------------------------------------------------------------------- #


@dataclass
class Alarm:
    enabled: bool
    hour: int
    minute: int
    days: int = 0  # bitmask; 0 = once
    snooze: bool = False

    def to_entry(self) -> bytes:
        if not (0 <= self.hour <= 23 and 0 <= self.minute <= 59):
            raise ValueError("invalid alarm time")
        return bytes(
            [
                1 if self.enabled else 0,
                self.hour,
                self.minute,
                self.days & 0x7F,
                1 if self.snooze else 0,
            ]
        )

    @classmethod
    def from_entry(cls, entry: bytes) -> Alarm | None:
        if len(entry) < ALARM_ENTRY_LEN or entry[1] == 0xFF or entry[2] == 0xFF:
            return None
        return cls(
            enabled=entry[0] == 1,
            hour=entry[1],
            minute=entry[2],
            days=entry[3] if entry[3] != 0xFF else 0,
            snooze=entry[4] == 1,
        )

    @property
    def day_list(self) -> list[str]:
        return mask_to_days(self.days)


def parse_alarm_packet(data: bytes) -> tuple[int, list[Alarm | None]] | None:
    """Parse `11 06 [base] [entry 5B]*n`. Returns (base_index, entries)."""
    if len(data) < 3 or data[0] != 0x11 or data[1] != CMD_GET_ALARMS:
        return None
    base = data[2]
    entries: list[Alarm | None] = []
    offset = 3
    while offset + ALARM_ENTRY_LEN <= len(data):
        entries.append(Alarm.from_entry(data[offset : offset + ALARM_ENTRY_LEN]))
        offset += ALARM_ENTRY_LEN
    return base, entries


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #


def is_night_window_enabled(sh: int, sm: int, eh: int, em: int) -> bool:
    length = ((eh * 60 + em) - (sh * 60 + sm)) % (24 * 60)
    return length != 1


@dataclass
class Settings:
    """Wraps the raw 20-byte settings packet so unknown bytes are preserved."""

    raw: bytearray = field(default_factory=lambda: bytearray(SETTINGS_LEN))

    @classmethod
    def parse(cls, data: bytes) -> Settings | None:
        if len(data) < 15 or data[0] != 0x13 or data[1] not in (0x01, 0x02):
            return None
        raw = bytearray(data[:SETTINGS_LEN])
        if len(raw) < SETTINGS_LEN:
            raw.extend(b"\x00" * (SETTINGS_LEN - len(raw)))
            raw[IDX_RINGTONE : IDX_RINGTONE + 4] = RINGTONES["digital_ringtone_2"]
        return cls(raw)

    def copy(self) -> Settings:
        return Settings(bytearray(self.raw))

    def to_write_packet(self) -> bytes:
        out = bytearray(self.raw)
        out[0] = 0x13
        out[1] = CMD_SET_SETTINGS
        return bytes(out)

    # -- simple fields
    @property
    def volume(self) -> int:
        return self.raw[IDX_VOLUME]

    @volume.setter
    def volume(self, value: int) -> None:
        self.raw[IDX_VOLUME] = max(1, min(5, int(value)))

    @property
    def sound_duration(self) -> int:
        return struct.unpack_from("<H", self.raw, IDX_SOUND_DURATION)[0]

    @sound_duration.setter
    def sound_duration(self, value: int) -> None:
        value = max(SOUND_DURATION_MIN, min(SOUND_DURATION_MAX, int(value)))
        struct.pack_into("<H", self.raw, IDX_SOUND_DURATION, value)

    @property
    def backlight_duration(self) -> int:
        return self.raw[IDX_BACKLIGHT]

    @backlight_duration.setter
    def backlight_duration(self, value: int) -> None:
        self.raw[IDX_BACKLIGHT] = max(0, min(255, int(value)))

    @property
    def day_brightness(self) -> int:
        """0-100."""
        return (self.raw[IDX_BRIGHTNESS] >> 4) * 10

    @day_brightness.setter
    def day_brightness(self, value: int) -> None:
        level = max(0, min(10, round(value / 10)))
        self.raw[IDX_BRIGHTNESS] = (level << 4) | (self.raw[IDX_BRIGHTNESS] & 0x0F)

    @property
    def night_brightness(self) -> int:
        """0-100."""
        return (self.raw[IDX_BRIGHTNESS] & 0x0F) * 10

    @night_brightness.setter
    def night_brightness(self, value: int) -> None:
        level = max(0, min(10, round(value / 10)))
        self.raw[IDX_BRIGHTNESS] = (self.raw[IDX_BRIGHTNESS] & 0xF0) | level

    # -- flags
    def _flag(self, bit: int) -> bool:
        return bool(self.raw[IDX_FLAGS] & bit)

    def _set_flag(self, bit: int, on: bool) -> None:
        if on:
            self.raw[IDX_FLAGS] |= bit
        else:
            self.raw[IDX_FLAGS] &= ~bit & 0xFF

    @property
    def english(self) -> bool:
        return self._flag(FLAG_ENGLISH)

    @english.setter
    def english(self, on: bool) -> None:
        self._set_flag(FLAG_ENGLISH, on)

    @property
    def time_12h(self) -> bool:
        return self._flag(FLAG_12H)

    @time_12h.setter
    def time_12h(self, on: bool) -> None:
        self._set_flag(FLAG_12H, on)

    @property
    def fahrenheit(self) -> bool:
        return self._flag(FLAG_FAHRENHEIT)

    @fahrenheit.setter
    def fahrenheit(self, on: bool) -> None:
        self._set_flag(FLAG_FAHRENHEIT, on)

    @property
    def alarms_enabled(self) -> bool:
        return not self._flag(FLAG_ALARMS_DISABLED)

    @alarms_enabled.setter
    def alarms_enabled(self, on: bool) -> None:
        self._set_flag(FLAG_ALARMS_DISABLED, not on)

    # -- timezone
    @property
    def tz_offset_minutes(self) -> int:
        minutes = self.raw[IDX_TZ_OFFSET] * 6
        return minutes if self.raw[IDX_TZ_SIGN] == 1 else -minutes

    @tz_offset_minutes.setter
    def tz_offset_minutes(self, minutes: int) -> None:
        self.raw[IDX_TZ_OFFSET] = min(255, round(abs(minutes) / 6))
        self.raw[IDX_TZ_SIGN] = 1 if minutes >= 0 else 0

    # -- night mode
    @property
    def night_start(self) -> tuple[int, int]:
        return self.raw[IDX_NIGHT_START_H], self.raw[IDX_NIGHT_START_M]

    @property
    def night_end(self) -> tuple[int, int]:
        return self.raw[IDX_NIGHT_END_H], self.raw[IDX_NIGHT_END_M]

    @property
    def night_mode_enabled(self) -> bool:
        return is_night_window_enabled(*self.night_start, *self.night_end)

    def set_night_window(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        self.raw[IDX_NIGHT_START_H], self.raw[IDX_NIGHT_START_M] = start
        self.raw[IDX_NIGHT_END_H], self.raw[IDX_NIGHT_END_M] = end
        self.raw[IDX_NIGHT_DISABLED] = 0 if self.night_mode_enabled else 1

    def disable_night_mode(self) -> None:
        self.set_night_window((0, 0), (0, 1))

    # -- ringtone
    @property
    def ringtone_signature(self) -> bytes:
        return bytes(self.raw[IDX_RINGTONE : IDX_RINGTONE + 4])

    @ringtone_signature.setter
    def ringtone_signature(self, sig: bytes) -> None:
        if len(sig) != 4:
            raise ValueError("signature must be 4 bytes")
        self.raw[IDX_RINGTONE : IDX_RINGTONE + 4] = sig

    @property
    def ringtone(self) -> str | None:
        sig = self.ringtone_signature
        for key, value in RINGTONES.items():
            if value == sig:
                return key
        return None


# --------------------------------------------------------------------------- #
# Advertisement
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Advertisement:
    temperature: float
    humidity: float
    battery: int | None


def is_cgd1_service_data(data: bytes) -> bool:
    return len(data) >= 2 and data[1] == ADV_MODEL_ID_CGD1


def parse_advertisement(data: bytes) -> Advertisement | None:
    if len(data) < 10:
        return None
    frame = data[0]
    if (frame >> 3) & 0x07 != 1 or frame & 0x01:
        return None
    if data[1] != ADV_MODEL_ID_CGD1:
        return None
    temperature = humidity = None
    battery = None
    offset = 8
    while offset + 2 <= len(data):
        obj_type, length = data[offset], data[offset + 1]
        start, end = offset + 2, offset + 2 + length
        if end > len(data):
            return None
        if obj_type == 0x01 and length == 4:
            t_raw, h_raw = struct.unpack_from("<hH", data, start)
            temperature, humidity = t_raw / 10, h_raw / 10
        elif obj_type == 0x02 and length == 1:
            battery = data[start]
        offset = end
    if temperature is None or humidity is None:
        return None
    return Advertisement(temperature, humidity, battery)
