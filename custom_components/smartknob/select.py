"""Current page of the knob."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartKnobConfigEntry
from .entity import SmartKnobEntity


async def async_setup_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    knob = entry.runtime_data
    if knob.pages:
        async_add_entities([PageSelect(knob)])


class PageSelect(SmartKnobEntity, SelectEntity):
    _attr_icon = "mdi:book-open-page-variant"

    def __init__(self, knob) -> None:
        super().__init__(knob, "page")

    @property
    def options(self) -> list[str]:
        # Names may repeat: number them so options stay unique
        return [f"{i + 1}. {name}" for i, name in enumerate(self.knob.page_names)]

    @property
    def current_option(self) -> str | None:
        opts = self.options
        return opts[self.knob.page_index] if 0 <= self.knob.page_index < len(opts) else None

    async def async_select_option(self, option: str) -> None:
        await self.knob.async_set_page(self.options.index(option))
