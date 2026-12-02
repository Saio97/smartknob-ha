"""Diagnostic sensors."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartKnobConfigEntry
from .entity import SmartKnobEntity


async def async_setup_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    if not entry.runtime_data.virtual:
        async_add_entities([WifiSignalSensor(entry.runtime_data)])


class WifiSignalSensor(SmartKnobEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_registry_enabled_default = False

    def __init__(self, knob) -> None:
        super().__init__(knob, "wifi_signal")

    @property
    def native_value(self) -> int | None:
        return self.knob.status.get("rssi")
