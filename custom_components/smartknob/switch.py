"""Automatic brightness (ambient light sensor)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartKnobConfigEntry
from .entity import SmartKnobEntity


async def async_setup_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([AutoBrightnessSwitch(entry.runtime_data)])


class AutoBrightnessSwitch(SmartKnobEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:brightness-auto"

    def __init__(self, knob) -> None:
        super().__init__(knob, "auto_brightness")

    @property
    def is_on(self) -> bool:
        return bool(self.knob.settings["auto_brightness"])

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.knob.async_set_setting("auto_brightness", True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.knob.async_set_setting("auto_brightness", False)
