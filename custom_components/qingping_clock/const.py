"""Constants for the Qingping CGD1 integration."""

DOMAIN = "qingping_clock"

CONF_TOKEN = "token"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_SYNC_TIMEZONE = "sync_timezone"

DEFAULT_SCAN_INTERVAL = 60  # minutes
MIN_SCAN_INTERVAL = 5
DEFAULT_SYNC_TIMEZONE = True

# Keep the BLE link open briefly so several changes share one connection.
DISCONNECT_DELAY = 20  # seconds

DEFAULT_NIGHT_WINDOW = ((22, 0), (7, 0))

# Alarm slots enabled by default in the entity registry (others only if in use).
DEFAULT_ENABLED_ALARM_SLOTS = 1

SERVICE_SET_ALARM = "set_alarm"
SERVICE_DELETE_ALARM = "delete_alarm"
