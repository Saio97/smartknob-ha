"""Presses and page changes, for automations."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartKnobConfigEntry
from .const import EVENT_PAGE_CHANGED, EVENT_PRESS
from .entity import SmartKnobEntity


async def async_setup_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([KnobEvent(entry.runtime_data)])


class KnobEvent(SmartKnobEntity, EventEntity):
    _attr_event_types = [EVENT_PRESS, EVENT_PAGE_CHANGED]
    _attr_icon = "mdi:gesture-tap"

    def __init__(self, knob) -> None:
        super().__init__(knob, "action")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.knob.async_add_event_listener(self._handle_event))

    @callback
    def _handle_event(self, event_type: str, data: dict[str, Any]) -> None:
        self._trigger_event(event_type, data)
        self.async_write_ha_state()
