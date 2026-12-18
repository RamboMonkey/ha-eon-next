"""Config flow for E.ON Next: API key, with re-auth and options."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_API_KEY
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector, SelectSelectorConfig, SelectSelectorMode, TextSelector, TextSelectorConfig,
    TextSelectorType,
)

from .api import EonNextAuthError, EonNextClient, EonNextError
from .const import (
    CONF_GAS_UNIT, CONF_IMPORT_STATS, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN,
    GAS_UNIT_KWH, GAS_UNIT_M3, MIN_SCAN_INTERVAL,
)

HELP_URL = "https://github.com/RamboMonkey/ha-eon-next#getting-your-api-key"
KEY_SCHEMA = vol.Schema({
    vol.Required(CONF_API_KEY): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
})


async def _validate(hass, api_key: str) -> tuple[str | None, str, str | None]:
    """Return (error key, details, first account number)."""
    client = EonNextClient(async_get_clientsession(hass), api_key)
    try:
        await client.login()
    except EonNextAuthError as err:
        return "invalid_auth", str(err), None
    except EonNextError as err:
        return "login_failed", str(err), None
    try:
        accounts = await client.get_accounts()
    except EonNextError as err:
        return "no_accounts", str(err), None
    return None, "", accounts[0].number


class EonNextConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        details = ""
        if user_input is not None:
            key = user_input[CONF_API_KEY].strip()
            error, details, account = await _validate(self.hass, key)
            if error:
                errors["base"] = error
            else:
                # unique id is only claimed after a successful login
                await self.async_set_unique_id(account)
                self._abort_if_unique_id_configured(updates={CONF_API_KEY: key})
                return self.async_create_entry(title=f"E.ON Next ({account})",
                                               data={CONF_API_KEY: key})
        return self.async_show_form(
            step_id="user", data_schema=KEY_SCHEMA, errors=errors,
            description_placeholders={"details": details, "help_url": HELP_URL})

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None
                                        ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        details = ""
        entry = self._get_reauth_entry()
        if user_input is not None:
            key = user_input[CONF_API_KEY].strip()
            error, details, _ = await _validate(self.hass, key)
            if error:
                errors["base"] = error
            else:
                # replaces any old email/password data with the key
                return self.async_update_reload_and_abort(entry, data={CONF_API_KEY: key})
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=KEY_SCHEMA, errors=errors,
            description_placeholders={"details": details, "help_url": HELP_URL})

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
