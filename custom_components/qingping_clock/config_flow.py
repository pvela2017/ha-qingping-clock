"""Config flow for the Qingping CGD1."""

from __future__ import annotations

import logging
import secrets
from typing import Any

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback

from . import protocol as p
from .client import CGD1Client, CGD1Error, PairingModeRequired, TokenRejected
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_SYNC_TIMEZONE,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SYNC_TIMEZONE,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def _is_cgd1(info: bluetooth.BluetoothServiceInfoBleak) -> bool:
    data = info.service_data.get(p.ADV_SERVICE_UUID)
    return data is not None and p.is_cgd1_service_data(data)


def _title(info: bluetooth.BluetoothServiceInfoBleak | None, address: str) -> str:
    suffix = address.replace(":", "")[-4:].upper()
    return f"Qingping CGD1 {suffix}"


class CGD1ConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._address: str | None = None
        self._discovery: bluetooth.BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, str] = {}

    # ------------------------------------------------------------------ #
    # Discovery / selection
    # ------------------------------------------------------------------ #

    async def async_step_bluetooth(
        self, discovery_info: bluetooth.BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        if not _is_cgd1(discovery_info):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._address = discovery_info.address
        self._discovery = discovery_info
        self.context["title_placeholders"] = {
            "name": _title(discovery_info, discovery_info.address)
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": _title(self._discovery, self._address)},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            self._address = address
            return await self.async_step_pair()

        current = self._async_current_ids(include_ignore=False)
        for info in bluetooth.async_discovered_service_info(self.hass, False):
            if info.address in current or info.address in self._discovered:
                continue
            if _is_cgd1(info):
                self._discovered[info.address] = (
                    f"{_title(info, info.address)} ({info.address})"
                )
        if not self._discovered:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): vol.In(self._discovered)}
            ),
        )

    # ------------------------------------------------------------------ #
    # Authentication
    # ------------------------------------------------------------------ #

    async def _validate(self, token: bytes, provision: bool) -> str | None:
        """Connect, authenticate, sync time. Returns error key or None."""
        assert self._address
        device = bluetooth.async_ble_device_from_address(self.hass, self._address, True)
        if device is None:
            return "not_connectable"
        client = CGD1Client(device, token)
        try:
            await client.connect()
            await client.authenticate(provision=provision)
            await client.sync_time()
        except PairingModeRequired:
            return "pairing_mode_required"
        except TokenRejected:
            return "token_rejected"
        except (CGD1Error, p.ProtocolError, TimeoutError) as err:
            _LOGGER.debug("Validation failed: %s", err)
            return "cannot_connect"
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error talking to %s", self._address)
            return "cannot_connect"
        finally:
            await client.disconnect()
        return None

    async def _finish(self, token_hex: str) -> ConfigFlowResult:
        if self.source == "reauth":
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates={CONF_TOKEN: token_hex}
            )
        return self.async_create_entry(
            title=_title(self._discovery, self._address),
            data={CONF_ADDRESS: self._address, CONF_TOKEN: token_hex},
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            token = secrets.token_bytes(16)
            if (error := await self._validate(token, provision=True)) is None:
                return await self._finish(token.hex())
            errors["base"] = error
        return self.async_show_form(step_id="pair", errors=errors)

    # ------------------------------------------------------------------ #
    # Reauth
    # ------------------------------------------------------------------ #

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        self._address = self._get_reauth_entry().unique_id
        return await self.async_step_pair()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return CGD1OptionsFlow()


class CGD1OptionsFlow(OptionsFlow):
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=1440)),
                    vol.Required(
                        CONF_SYNC_TIMEZONE,
                        default=options.get(CONF_SYNC_TIMEZONE, DEFAULT_SYNC_TIMEZONE),
                    ): bool,
                }
            ),
        )
