"""Brightness and haptic strength settings."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartKnobConfigEntry
from .entity import SmartKnobEntity

# key, setting, max raw value (raw value at 100 %), icon
NUMBERS = [
    ("led_brightness", 255, "mdi:led-on"),
    ("display_brightness", 255, "mdi:brightness-6"),
    ("detent_scale", 1.0, "mdi:vibrate"),
]


async def async_setup_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    knob = entry.runtime_data
    async_add_entities(SettingNumber(knob, key, full, icon) for key, full, icon in NUMBERS)


class SettingNumber(SmartKnobEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_step = 5
    _attr_mode = NumberMode.SLIDER

    def __init__(self, knob, key: str, full: float, icon: str) -> None:
        super().__init__(knob, key)
        self._key = key
        self._full = full
        self._attr_icon = icon
        # Detent strength can go up to 200 %
        self._attr_native_max_value = 200 if key == "detent_scale" else 100

    @property
    def native_value(self) -> float:
        return round(self.knob.settings[self._key] / self._full * 100)

    async def async_set_native_value(self, value: float) -> None:
        raw = value / 100 * self._full
        await self.knob.async_set_setting(self._key, round(raw) if isinstance(self._full, int) else round(raw, 2))
