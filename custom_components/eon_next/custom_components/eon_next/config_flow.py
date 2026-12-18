"""Config flow for E.ON Next: email + password, with re-auth and options."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector, SelectSelectorConfig, SelectSelectorMode,
)

from .api import EonNextAuthError, EonNextClient, EonNextError
from .const import (
    CONF_GAS_UNIT, CONF_IMPORT_STATS, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN,
    GAS_UNIT_KWH, GAS_UNIT_M3, MIN_SCAN_INTERVAL,
)

CRED_SCHEMA = vol.Schema({vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str})


async def _validate(hass, email: str, password: str) -> tuple[str | None, str]:
    """Return (error key, details for the message)."""
    client = EonNextClient(async_get_clientsession(hass), email, password)
    try:
        await client.login()
    except EonNextAuthError as err:
        return "invalid_auth", str(err)
    except EonNextError as err:
        return "login_failed", str(err)
    try:
        await client.get_accounts()
    except EonNextError as err:
        return "no_accounts", str(err)
    return None, ""


class EonNextConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        details = ""
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            await self.async_set_unique_id(email.lower())
            self._abort_if_unique_id_configured()
            error, details = await _validate(self.hass, email, user_input[CONF_PASSWORD])
            if error:
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title=f"E.ON Next ({email})",
                    data={CONF_EMAIL: email, CONF_PASSWORD: user_input[CONF_PASSWORD]})
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CRED_SCHEMA, {CONF_EMAIL: (user_input or {}).get(CONF_EMAIL, "")}),
            errors=errors, description_placeholders={"details": details})

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None
                                        ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        details = ""
        entry = self._get_reauth_entry()
        if user_input is not None:
            error, details = await _validate(self.hass, entry.data[CONF_EMAIL], user_input[CONF_PASSWORD])
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"email": entry.data[CONF_EMAIL], "details": details},
            errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EonNextOptionsFlow()


class EonNextOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o = self.config_entry.options
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Required(CONF_SCAN_INTERVAL, default=o.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)):
                vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=1440)),
            vol.Required(CONF_GAS_UNIT, default=o.get(CONF_GAS_UNIT, GAS_UNIT_M3)):
                SelectSelector(SelectSelectorConfig(
                    options=[GAS_UNIT_M3, GAS_UNIT_KWH], translation_key="gas_unit",
                    mode=SelectSelectorMode.DROPDOWN)),
            vol.Required(CONF_IMPORT_STATS, default=o.get(CONF_IMPORT_STATS, True)): bool,
        }))
