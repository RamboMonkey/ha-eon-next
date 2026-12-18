from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.components.recorder import get_instance
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.eon_next.api import Account, Meter, EonNextAuthError
from custom_components.eon_next.const import DOMAIN


def _intervals():
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(days=1)
    start = end - timedelta(days=3)
    out, t = [], start
    while t < end:
        out.append({"consumption": 0.25, "interval_start": t.isoformat(),
                    "interval_end": (t + timedelta(minutes=30)).isoformat()})
        t += timedelta(minutes=30)
    return out


def _accounts():
    return [Account("A-123", 4250, [
        Meter("A-123", "electricity", "1", "21E000", "1900000000000", device_id="AA-BB"),
        Meter("A-123", "gas", "2", "G4P000", "1234567890"),
    ])]


P = "custom_components.eon_next.api.EonNextClient"


async def test_flow_and_setup(recorder_mock, hass):
    with patch(f"{P}.login", AsyncMock()), \
         patch(f"{P}.get_accounts", AsyncMock(return_value=_accounts())), \
         patch(f"{P}.get_balance", AsyncMock(return_value=4250)), \
         patch(f"{P}.get_consumption", AsyncMock(return_value=_intervals())), \
         patch(f"{P}.get_latest_reading", AsyncMock(return_value=(12345.6, "2026-12-17T00:00:00Z"))), \
         patch(f"{P}.get_telemetry", AsyncMock(return_value={"demand": 532.0, "readAt": "now"})):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": "Me@x.com", "password": "pw"})
        assert r["type"] == "create_entry", r
        await hass.async_block_till_done()

        states = {s.entity_id: s.state for s in hass.states.async_all("sensor")}
        print(states)
        assert any(v == "42.5" for v in states.values())
        assert any(v == "532.0" for v in states.values())
        assert any(v == "12.0" for v in states.values())   # last full day: 48 * 0.25
        await async_wait_recording_done(hass)

        stats = await get_instance(hass).async_add_executor_job(
            statistics_during_period, hass, dt_util.utcnow() - timedelta(days=10), None,
            {"eon_next:electricity_21e000_consumption"}, "hour", None, {"sum"})
        rows = stats["eon_next:electricity_21e000_consumption"]
        assert len(rows) == 72 and rows[-1]["sum"] == 36.0, rows[-1]

        # second poll must not double count
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        await entry.runtime_data.coordinator.async_refresh()
        await hass.async_block_till_done(); await async_wait_recording_done(hass)
        stats = await get_instance(hass).async_add_executor_job(
            statistics_during_period, hass, dt_util.utcnow() - timedelta(days=10), None,
            {"eon_next:electricity_21e000_consumption"}, "hour", None, {"sum"})
        assert stats["eon_next:electricity_21e000_consumption"][-1]["sum"] == 36.0


async def test_bad_login(recorder_mock, hass):
    with patch(f"{P}.login", AsyncMock(side_effect=EonNextAuthError("no"))):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": "a@b.c", "password": "x"})
        assert r["errors"] == {"base": "invalid_auth"}, r
