# Qingping CGD1 Alarm Clock for Home Assistant

Custom Home Assistant integration for the **Qingping CGD1** Bluetooth alarm clock (`cgllc.clock.dove`). It uses the reverse-engineered BLE protocol documented by [clOwOck](https://github.com/MrBoombastic/clOwOck).

## What it does

| Type | Entities |
|---|---|
| Sensors (passive, no connection) | Temperature, humidity, battery, signal (RSSI, disabled by default) |
| Switches | Alarms (master switch), night mode, Alarm 1–16 |
| Time | Night mode start/end, time of each alarm |
| Numbers | Volume (1–5), brightness, night brightness, backlight duration, alarm sound duration |
| Selects | Ringtone, 12/24 h format, °C/°F, clock language |
| Buttons | Sync time, test sound, refresh |
| Actions | `qingping_clock.set_alarm`, `qingping_clock.delete_alarm` |

- **Time and time zone**: on every connection it syncs the time and, if the option is enabled (default), sets the clock's UTC offset to match Home Assistant's. This way the clock also follows daylight saving time changes automatically, something the firmware doesn't do on its own.
- **Battery**: sensors are read from BLE advertisements, without connecting. The clock is only connected to when polling (every 60 min by default, configurable) and when something changes. The connection is closed after 20 s of inactivity, so several changes in a row share a single connection.
- Alarms 1–4, and any that are already in use, are enabled by default. The remaining slots appear disabled in the entity registry and you can enable them.

## Requirements

- Home Assistant 2025.1 or later with Bluetooth. This can be a local adapter or an **ESPHome Bluetooth proxy with active connections** (`bluetooth_proxy: active: true`).
- The clock must be within range of a *connectable* adapter or proxy.

## Installation

**HACS (custom repository):** push this folder to a GitHub repo, add it in HACS → ⋮ → Custom repositories (type *Integration*), install and restart.

**Manual:** copy `custom_components/qingping_clock` into `config/custom_components/` and restart Home Assistant.

## Configuration

The clock is usually discovered automatically under *Settings → Devices & services*. If it doesn't show up, add the **Qingping CGD1 Alarm Clock** integration manually.

To pair it, hold the clock's top button for 2–3 s until the Bluetooth icon blinks, then press *Submit*. Note: the clock only stores **one** token, so if it was paired with the clOwOck or Qingping+ app, that app will stop working.

If the clock rejects the token later on (for example, because you paired it with your phone again), Home Assistant will ask you to re-authenticate.

**Options:** polling interval in minutes and time zone sync.

## Examples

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

## Notes and limitations

- Home Assistant's official **Qingping** integration may also detect this clock and create temperature and humidity sensors. You can ignore it, since this integration already includes them.
- Turning off night mode on this firmware means setting a 1-minute window (00:00–00:01), just like clOwOck and the official app do. Home Assistant remembers the last real window so it can restore it.
- Uploading custom ringtones is not included. You can select "Custom 1/2" if you already uploaded audio with clOwOck.
- It has been tested against a simulated clock implementing the documented protocol, not against real hardware. If something fails, enable debug logging:

```yaml
logger:
  logs:
    custom_components.qingping_clock: debug
```

## Tests

```bash
pip install pytest-homeassistant-custom-component
pytest
```

## Credits

Protocol: [MrBoombastic/clOwOck](https://github.com/MrBoombastic/clOwOck) (WTFPL license). This integration is an independent Python reimplementation based on that specification.
