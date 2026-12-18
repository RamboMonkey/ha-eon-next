"""E.ON Next integration for Home Assistant."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EonNextAuthError, EonNextClient, EonNextError
from .const import ELECTRICITY
from .coordinator import EonNextCoordinator, EonNextLiveCoordinator

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]


@dataclass
class EonNextData:
    coordinator: EonNextCoordinator
    live: EonNextLiveCoordinator | None


type EonNextConfigEntry = ConfigEntry[EonNextData]


async def async_setup_entry(hass: HomeAssistant, entry: EonNextConfigEntry) -> bool:
    if CONF_API_KEY not in entry.data:
        # set up with email/password before E.ON Next's Auth0 change: ask for an API key
        raise ConfigEntryAuthFailed("E.ON Next now needs an API key instead of a password")
    client = EonNextClient(async_get_clientsession(hass), entry.data[CONF_API_KEY])
    try:
        await client.login()
        accounts = await client.get_accounts()
    except EonNextAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except EonNextError as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = EonNextCoordinator(hass, entry, client, accounts)
    await coordinator.async_config_entry_first_refresh()

    # Live telemetry: only kept if the API actually returns a demand value
    live = None
    candidates = [m for m in coordinator.meters if m.fuel == ELECTRICITY and m.device_id]
    if candidates:
        live = EonNextLiveCoordinator(hass, entry, client, candidates)
        await live.async_refresh()
        if not live.last_update_success or not live.data:
            _LOGGER.info("E.ON Next live telemetry not available for this account; skipping")
            live = None

    entry.runtime_data = EonNextData(coordinator, live)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EonNextConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _reload(hass: HomeAssistant, entry: EonNextConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
