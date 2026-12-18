"""E.ON Next sensors."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorStateClass,
)
from homeassistant.const import UnitOfEnergy, UnitOfPower, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import EonNextConfigEntry
from .api import Meter
from .const import DOMAIN, ELECTRICITY
from .coordinator import EonNextCoordinator, EonNextLiveCoordinator, consumption_unit


async def async_setup_entry(hass: HomeAssistant, entry: EonNextConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    data = entry.runtime_data
    coord = data.coordinator
    entities: list[SensorEntity] = []
    for acc in coord.accounts:
        entities.append(BalanceSensor(coord, acc.number))
    for m in coord.meters:
        entities += [
            LatestIntervalSensor(coord, m),
            LastDaySensor(coord, m),
            MeterReadingSensor(coord, m),
        ]
    if data.live:
        entities += [LivePowerSensor(data.live, m) for m in data.live.meters]
    async_add_entities(entities)


def meter_device(m: Meter) -> DeviceInfo:
    fuel = "Electricity" if m.fuel == ELECTRICITY else "Gas"
    return DeviceInfo(
        identifiers={(DOMAIN, m.key)},
        name=f"E.ON Next {fuel} meter",
        manufacturer="E.ON Next",
        model=f"{fuel} meter",
        serial_number=m.serial,
    )


def _energy_class(unit: str) -> SensorDeviceClass:
    return SensorDeviceClass.GAS if unit == UnitOfVolume.CUBIC_METERS else SensorDeviceClass.ENERGY


class _MeterSensor(CoordinatorEntity[EonNextCoordinator], SensorEntity):
    _attr_has_entity_name = True
    field: str = ""

    def __init__(self, coordinator: EonNextCoordinator, meter: Meter) -> None:
        super().__init__(coordinator)
        self.meter = meter
        self._attr_unique_id = f"{meter.key}_{self.field}"
        self._attr_device_info = meter_device(meter)

    @property
    def _item(self) -> dict[str, Any] | None:
        return ((self.coordinator.data or {}).get("meters", {}).get(self.meter.key) or {}).get(self.field)

    @property
    def available(self) -> bool:
        return super().available and self._item is not None

    @property
    def native_value(self):
        item = self._item
        return item["value"] if item else None


class LatestIntervalSensor(_MeterSensor):
    """Most recent half-hour E.ON Next has published (usually 1-2 days old)."""
    field = "latest"
    _attr_translation_key = "latest_interval"
    _attr_suggested_display_precision = 3

    def __init__(self, coordinator, meter):
        super().__init__(coordinator, meter)
        self._attr_native_unit_of_measurement = consumption_unit(meter, coordinator.config_entry)
        self._attr_device_class = _energy_class(self._attr_native_unit_of_measurement)

    @property
    def extra_state_attributes(self):
        item = self._item or {}
        return {"interval_start": item.get("interval_start"), "interval_end": item.get("interval_end")}


class LastDaySensor(_MeterSensor):
    """Total for the most recent complete day."""
    field = "last_day"
    _attr_translation_key = "last_day"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, meter):
        super().__init__(coordinator, meter)
        self._attr_native_unit_of_measurement = consumption_unit(meter, coordinator.config_entry)
        self._attr_device_class = _energy_class(self._attr_native_unit_of_measurement)

    @property
    def extra_state_attributes(self):
        return {"date": (self._item or {}).get("date")}


class MeterReadingSensor(_MeterSensor):
    """Latest register reading recorded by E.ON Next."""
    field = "reading"
    _attr_translation_key = "meter_reading"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, coordinator, meter):
        super().__init__(coordinator, meter)
        if meter.fuel == ELECTRICITY:
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
            self._attr_device_class = SensorDeviceClass.ENERGY
        else:
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
            self._attr_device_class = SensorDeviceClass.GAS

    @property
    def extra_state_attributes(self):
        return {"read_at": (self._item or {}).get("read_at")}


class BalanceSensor(CoordinatorEntity[EonNextCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "balance"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "GBP"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: EonNextCoordinator, number: str) -> None:
        super().__init__(coordinator)
        self.number = number
        self._attr_unique_id = f"account_{number}_balance"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"account_{number}")},
            name=f"E.ON Next account {number}",
            manufacturer="E.ON Next",
            model="Account",
        )

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("balances", {}).get(self.number)


class LivePowerSensor(CoordinatorEntity[EonNextLiveCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "live_power"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    def __init__(self, coordinator: EonNextLiveCoordinator, meter: Meter) -> None:
        super().__init__(coordinator)
        self.meter = meter
        self._attr_unique_id = f"{meter.key}_live_power"
        self._attr_device_info = meter_device(meter)

    @property
    def native_value(self):
        item = (self.coordinator.data or {}).get(self.meter.key)
        return item["demand"] if item else None

    @property
    def extra_state_attributes(self):
        item = (self.coordinator.data or {}).get(self.meter.key) or {}
        return {"read_at": item.get("read_at")}
