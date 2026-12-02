"""Base entity for SmartKnob."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .knob import SmartKnob


class SmartKnobEntity(Entity):
    """Entity bound to one knob, updated when the knob reports something."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, knob: SmartKnob, key: str) -> None:
        self.knob = knob
        self._attr_unique_id = f"{knob.knob_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, knob.knob_id)},
            name=knob.entry.title,
            manufacturer="SmartKnob (DIY, scottbez1)",
            model="SmartKnob virtuale" if knob.virtual else "SmartKnob View",
            sw_version=None if knob.virtual else knob.firmware_version,
        )

    @property
    def available(self) -> bool:
        return self.knob.connected

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.knob.async_add_listener(self._handle_update))

    def _handle_update(self) -> None:
        self.async_write_ha_state()
