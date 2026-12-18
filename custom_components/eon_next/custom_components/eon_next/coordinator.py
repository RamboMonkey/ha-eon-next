"""Coordinators: one for account/consumption data (slow), one for live telemetry (fast, optional)."""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMetaData
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Account, EonNextAuthError, EonNextClient, EonNextError, Meter
from .const import (
    CONF_GAS_UNIT, CONF_IMPORT_STATS, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN, GAS,
    GAS_UNIT_KWH, GAS_UNIT_M3, HISTORY_DAYS, MIN_SCAN_INTERVAL, TELEMETRY_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
FIRST_IMPORT_DAYS = 30


def consumption_unit(meter: Meter, entry: ConfigEntry) -> str:
    if meter.fuel == GAS and entry.options.get(CONF_GAS_UNIT, GAS_UNIT_M3) == GAS_UNIT_M3:
        return UnitOfVolume.CUBIC_METERS
    return UnitOfEnergy.KILO_WATT_HOUR


class EonNextCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: EonNextClient,
                 accounts: list[Account]) -> None:
        minutes = max(MIN_SCAN_INTERVAL, entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=timedelta(minutes=minutes))
        self.client = client
        self.accounts = accounts

    @property
    def meters(self) -> list[Meter]:
        return [m for a in self.accounts for m in a.meters]

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            balances = {}
            for acc in self.accounts:
                bal = await self.client.get_balance(acc.number)
                balances[acc.number] = None if bal is None else bal / 100
            meters: dict[str, Any] = {}
            for meter in self.meters:
                meters[meter.key] = await self._update_meter(meter)
        except EonNextAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EonNextError as err:
            raise UpdateFailed(str(err)) from err
        return {"balances": balances, "meters": meters}

    async def _update_meter(self, meter: Meter) -> dict[str, Any]:
        now = dt_util.utcnow()
        stat_id = statistic_id(meter)
        last = await self._last_stat(stat_id) if self._stats_enabled else None
        since = now - timedelta(days=HISTORY_DAYS)
        if self._stats_enabled:
            since = min(since, last[0] - timedelta(hours=1)) if last else now - timedelta(days=FIRST_IMPORT_DAYS)

        out: dict[str, Any] = {"latest": None, "last_day": None, "reading": None}
        try:
            intervals = await self.client.get_consumption(meter, since)
        except EonNextAuthError:
            raise
        except EonNextError as err:
            _LOGGER.warning("Consumption for %s unavailable: %s", meter.serial, err)
            intervals = []

        if intervals:
            last_iv = intervals[-1]
            out["latest"] = {
                "value": round(float(last_iv["consumption"]), 3),
                "interval_start": last_iv.get("interval_start"),
                "interval_end": last_iv.get("interval_end"),
            }
            out["last_day"] = _last_full_day(intervals)
            if self._stats_enabled:
                await self._import(meter, stat_id, intervals, last)

        try:
            reading = await self.client.get_latest_reading(meter)
            if reading:
                out["reading"] = {"value": reading[0], "read_at": reading[1]}
        except EonNextAuthError:
            raise
        except EonNextError as err:
            _LOGGER.debug("Readings for %s unavailable: %s", meter.serial, err)
        return out

    @property
    def _stats_enabled(self) -> bool:
        return self.config_entry.options.get(CONF_IMPORT_STATS, True)

    async def _last_stat(self, stat_id: str) -> tuple[datetime, float] | None:
        res = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, 1, stat_id, True, {"sum"})
        rows = res.get(stat_id)
        if not rows:
            return None
        start = rows[0]["start"]
        if not isinstance(start, datetime):
            start = dt_util.utc_from_timestamp(start)
        return start, float(rows[0].get("sum") or 0)

    async def _import(self, meter: Meter, stat_id: str, intervals: list[dict],
                      last: tuple[datetime, float] | None) -> None:
        """Push hourly totals into long-term statistics at the times they really happened."""
        hourly: dict[datetime, float] = defaultdict(float)
        halves: dict[datetime, int] = defaultdict(int)
        for iv in intervals:
            start = dt_util.parse_datetime(iv["interval_start"])
            if start is None:
                continue
            hour = dt_util.as_utc(start).replace(minute=0, second=0, microsecond=0)
            hourly[hour] += float(iv["consumption"])
            halves[hour] += 1

        last_start, total = last if last else (None, 0.0)
        stats: list[StatisticData] = []
        for hour in sorted(hourly):
            if last_start and hour <= last_start:
                continue
            if halves[hour] < 2:   # hour not complete yet, wait for the next poll
                break
            total += hourly[hour]
            stats.append(StatisticData(start=hour, state=hourly[hour], sum=total))
        if not stats:
            return

        unit = consumption_unit(meter, self.config_entry)
        meta: dict[str, Any] = {
            "has_mean": False,
            "has_sum": True,
            "name": f"E.ON Next {meter.fuel} {meter.serial}",
            "source": DOMAIN,
            "statistic_id": stat_id,
            "unit_of_measurement": unit,
        }
        try:  # newer HA versions
            from homeassistant.components.recorder.models import StatisticMeanType
            meta["mean_type"] = StatisticMeanType.NONE
            meta["unit_class"] = "volume" if unit == UnitOfVolume.CUBIC_METERS else "energy"
        except ImportError:
            pass
        async_add_external_statistics(self.hass, StatisticMetaData(**meta), stats)
        _LOGGER.debug("Imported %d hourly stats for %s", len(stats), stat_id)


def statistic_id(meter: Meter) -> str:
    slug = "".join(c if c.isalnum() else "_" for c in meter.key.lower())
    return f"{DOMAIN}:{slug}_consumption"


def _last_full_day(intervals: list[dict]) -> dict[str, Any] | None:
    """Most recent local (UK) day that has all its half-hours."""
    days: dict[Any, list[float]] = defaultdict(list)
    for iv in intervals:
        start = dt_util.parse_datetime(iv["interval_start"])
        if start is not None:
            days[dt_util.as_local(start).date()].append(float(iv["consumption"]))
    for day in sorted(days, reverse=True):
        if len(days[day]) >= 46:   # 46/48/50 on clock-change days
            return {"date": day.isoformat(), "value": round(sum(days[day]), 3)}
    return None


class EonNextLiveCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls smartMeterTelemetry for meters that support it."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: EonNextClient,
                 meters: list[Meter]) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN}_live",
                         update_interval=timedelta(seconds=TELEMETRY_INTERVAL))
        self.client = client
        self.meters = meters

    async def _async_update_data(self) -> dict[str, Any]:
        out = {}
        try:
            for m in self.meters:
                row = await self.client.get_telemetry(m.device_id)  # type: ignore[arg-type]
                if row and row.get("demand") is not None:
                    out[m.key] = {"demand": float(row["demand"]), "read_at": row.get("readAt")}
        except EonNextAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EonNextError as err:
            raise UpdateFailed(str(err)) from err
        return out
