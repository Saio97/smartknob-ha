"""SmartKnob integration: haptic knobs that control Home Assistant entities."""

from __future__ import annotations

from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_KEY, CONF_KNOB_ID, CONF_VIRTUAL, DOMAIN
from .firmware import FirmwareView
from .knob import SmartKnob
from .virtual import VirtualKnob, VirtualKnobView, register_virtual, unregister_virtual

PLATFORMS = [
    Platform.EVENT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type SmartKnobConfigEntry = ConfigEntry[SmartKnob]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    hass.http.register_view(FirmwareView(hass))
    hass.http.register_view(VirtualKnobView(hass))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry) -> bool:
    virtual: VirtualKnob | None = None
    if entry.data.get(CONF_VIRTUAL):
        virtual = VirtualKnob(entry.data[CONF_KNOB_ID], entry.data[CONF_KEY])
        await virtual.start()
        register_virtual(hass, virtual)
        panel = f"smartknob-{entry.data[CONF_KNOB_ID]}"
        frontend.async_register_built_in_panel(
            hass,
            "iframe",
            sidebar_title=entry.title,
            sidebar_icon="mdi:knob",
            frontend_url_path=panel,
            config={"url": f"/api/smartknob/virtual/{virtual.ui_token}/"},
            require_admin=True,
        )

        async def _stop_virtual() -> None:
            frontend.async_remove_panel(hass, panel)
            unregister_virtual(hass, virtual)
            await virtual.stop()

        entry.async_on_unload(_stop_virtual)

    knob = SmartKnob(hass, entry, port=virtual.port if virtual else None)
    entry.runtime_data = knob
    await knob.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: SmartKnobConfigEntry) -> None:
    """Pages changed: reload so the knob gets the new pages and entities are rebuilt."""
    if entry.options.get("pages") != entry.runtime_data.pages:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    knob = getattr(entry, "runtime_data", None)
    if unloaded and knob is not None:
        await knob.async_stop()
    return unloaded
