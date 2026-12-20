[![Version](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fpvela2017%2Fha-qingping-clock%2Fmain%2Fcustom_components%2Fqingping_clock%2Fmanifest.json&query=%24.version&label=version&style=for-the-badge&color=blue)](custom_components/qingping_clock/manifest.json) [![Home Assistant](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fpvela2017%2Fha-qingping-clock%2Fmain%2Fhacs.json&query=%24.homeassistant&label=Home%20Assistant&suffix=%2B&style=for-the-badge&color=yellow)](https://www.home-assistant.io)<br/>
[![HACS Custom](https://img.shields.io/badge/HACS-custom-blue.svg?style=for-the-badge)](https://hacs.xyz) [![Issues](https://img.shields.io/github/issues/pvela2017/ha-qingping-clock.svg?style=for-the-badge&color=yellow)](https://github.com/pvela2017/ha-qingping-clock/issues)

<div align="center"><img src="custom_components/qingping_clock/brand/icon@2x.png" alt="Qingping Alarm Clock" width="200px"></div>

## Monitor and control your Qingping alarm clock from Home Assistant

`Qingping Alarm Clock` is a custom integration for Home Assistant to monitor and control the **Qingping CGD1** Bluetooth alarm clock (`cgllc.clock.dove`).

The integration talks to the clock directly over Bluetooth, with no cloud or account, using the reverse-engineered protocol documented by [clOwOck](https://github.com/MrBoombastic/clOwOck).

> [!NOTE]
> It has been tested against a simulated clock implementing the documented protocol, not against real hardware.

## Requirements

- Home Assistant 2026.12.2 or later with Bluetooth. This can be a local adapter or an **ESPHome Bluetooth proxy with active connections** (`bluetooth_proxy: active: true`).
- The clock must be within range of a *connectable* adapter or proxy.

## Installation

#### HACS

Add this repository to HACS as a custom repository:
`HACS -> ⋮ -> Custom repositories`, with the URL `https://github.com/pvela2017/ha-qingping-clock` and the type `Integration`. Then install it and restart Home Assistant.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=pvela2017&repository=ha-qingping-clock&category=integration)

#### Manual

Copy `custom_components/qingping_clock/` to `custom_components/qingping_clock/` in your Home Assistant configuration folder and restart Home Assistant.

## Usage

The clock is usually discovered automatically under `Settings -> Devices & services`. If it doesn't show up, add it manually:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=qingping_clock)

### Pairing

Hold the clock's top button for 2–3 s until the Bluetooth icon blinks, then press `Submit`.

> [!IMPORTANT]
> The clock only stores **one** token. If it was paired with the clOwOck or Qingping+ app, that app will stop working.

If the clock rejects the token later on (for example, because you paired it with your phone again), Home Assistant will ask you to re-authenticate.

### Options

| Option | Default | Description |
| --- | --- | --- |
| Polling interval | 60 min | How often to connect and read settings and alarms (5–1440 min). Each connection uses some battery. |
| Time zone sync | On | Keeps the clock's UTC offset in sync with Home Assistant. |

You can change them later from the integrations page:

[![Open your Home Assistant instance and show your integrations.](https://my.home-assistant.io/badges/integrations.svg)](https://my.home-assistant.io/redirect/integrations/)

## Features

| Platform | Entities |
| --- | --- |
| `sensor` | Temperature, humidity, battery, signal (RSSI, disabled by default) |
| `switch` | Alarms (master switch), night mode, Alarm 1–16 |
| `time` | Night mode start/end, time of each alarm |
| `number` | Volume (1–5), brightness, night brightness, backlight duration, alarm sound duration |
| `select` | Ringtone, 12/24 h format, °C/°F, clock language |
| `button` | Sync time, test sound, refresh |

Alarms 1–4, and any that are already in use, are enabled by default. The remaining slots appear disabled in the entity registry and you can enable them.

### Time and time zone

Every connection syncs the time and, if the option is enabled, the clock's UTC offset. This way the clock also follows daylight saving time changes, something the firmware doesn't do on its own.

### Battery use

Sensors are read from BLE advertisements, without connecting. The integration only connects when polling and when something changes. The connection is closed after 20 s of inactivity, so several changes in a row share a single connection.

## Actions

| Action | Description |
| --- | --- |
| `qingping_clock.set_alarm` | Create or change the alarm in a slot: `time`, `days`, `snooze`, `enabled` |
| `qingping_clock.delete_alarm` | Clear an alarm slot |

### Examples

```yaml
# Weekday alarm at 07:00 with snooze, in slot 2
action: qingping_clock.set_alarm
target:
  entity_id: switch.qingping_cgd1_eeff_alarm_2
data:
  time: "07:00:00"
  days: [mon, tue, wed, thu, fri]
  snooze: true
  enabled: true
```

```yaml
# Turn off all alarms while you're on vacation
automation:
  - alias: Vacation without alarm clock
    triggers:
      - trigger: state
        entity_id: input_boolean.vacation
        to: "on"
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.qingping_cgd1_eeff_alarms
```

`days: []` = rings only once. Entity names depend on the last 4 digits of the MAC address.

## Limitations

- Home Assistant's official **Qingping** integration may also detect this clock and create temperature and humidity sensors. You can ignore it, since this integration already includes them.
- Turning off night mode on this firmware means setting a 1-minute window (00:00–00:01), just like clOwOck and the official app do. Home Assistant remembers the last real window so it can restore it.
- Uploading custom ringtones is not included. You can select "Custom 1/2" if you already uploaded audio with clOwOck.

## Troubleshooting

If something fails, enable debug logging and [open an issue](https://github.com/pvela2017/ha-qingping-clock/issues):

```yaml
logger:
  logs:
    custom_components.qingping_clock: debug
```

## Development

```bash
pip install pytest-homeassistant-custom-component
pytest
```

## Credits

Protocol: [MrBoombastic/clOwOck](https://github.com/MrBoombastic/clOwOck) (WTFPL license). This integration is an independent Python reimplementation based on that specification.
