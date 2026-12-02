"""Virtual knob: config flow, panel, and control through the panel WebSocket."""

from __future__ import annotations

import asyncio

from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.smartknob.const import DOMAIN
from custom_components.smartknob.virtual import format_value

from .test_init import settle


async def add_virtual(hass: HomeAssistant, name: str = "Prova") -> config_entries.ConfigEntry:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "virtual"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"name": name})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


def test_format_value() -> None:
    page = {"min": 0, "fmt": {"scale": 5, "suffix": "%", "zero": "OFF"}}
    assert format_value(page, 9) == "45%"
    assert format_value(page, 0) == "OFF"
    assert format_value({"min": 14, "fmt": {"scale": 0.5, "dec": 1}}, 43) == "21.5"
    assert format_value({"min": 0, "fmt": {"labels": ["A", "B"]}}, 5) == "B"


async def test_virtual_knob(hass: HomeAssistant, hass_client_no_auth, socket_enabled) -> None:
    hass.config.language = "it"
    hass.states.async_set("light.sala", "on", {"brightness": 128})
    turn_on = async_mock_service(hass, "light", "turn_on")
    toggle = async_mock_service(hass, "light", "toggle")

    entry = await add_virtual(hass)
    knob = entry.runtime_data
    await settle(hass, lambda: knob.connected)

    # Sidebar panel
    panels = hass.data["frontend_panels"]
    panel = panels[f"smartknob-{knob.knob_id}"]
    url = panel.config["url"]
    client = await hass_client_no_auth()
    resp = await client.get(url)
    assert resp.status == 200 and "SmartKnob virtuale" in await resp.text()
    assert (await client.get("/api/smartknob/virtual/wrong/")).status == 404

    # Add a page through the options flow
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_page"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"type": "light"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entity_id": "light.sala", "name": "Luce"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "save"})
    await hass.async_block_till_done()
    knob = entry.runtime_data
    await settle(hass, lambda: knob.connected)

    ws = await client.ws_connect(url + "ws")
    render = await ws.receive_json()
    for _ in range(50):
        if render["title"] == "Luce":
            break
        render = await asyncio.wait_for(ws.receive_json(), 5)
    assert render["value"] == "50%" and render["subtitle"] == "Acceso"

    # Turn the virtual knob -> HA service call (rate limited, last value wins)
    await ws.send_json({"action": "rotate", "delta": 1})
    await ws.send_json({"action": "rotate", "delta": 1})
    await settle(hass, lambda: turn_on and turn_on[-1].data.get("brightness_pct") == 60)

    # State change in HA -> panel (after the echo suppression window)
    await asyncio.sleep(1.6)
    hass.states.async_set("light.sala", "on", {"brightness": 255})
    async with asyncio.timeout(5):
        while True:
            render = await ws.receive_json()
            if render["value"] == "100%":
                break

    await ws.send_json({"action": "press"})
    await settle(hass, lambda: toggle)
    await ws.close()

    # No firmware/Wi-Fi entities for the virtual knob
    assert not [s for s in hass.states.async_entity_ids("update") if "smartknob" in s]

    # Unload removes the panel
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert f"smartknob-{knob.knob_id}" not in hass.data["frontend_panels"]


async def test_copy_pages(hass: HomeAssistant, socket_enabled) -> None:
    source = await add_virtual(hass, "Virtuale")
    hass.config_entries.async_update_entry(source, options={"pages": [{"id": "aa", "type": "light", "name": "Luce", "entity_id": "light.sala", "hue": 30}]})
    await hass.async_block_till_done()
    target = await add_virtual(hass, "Vera")

    result = await hass.config_entries.options.async_init(target.entry_id)
    assert "copy_pages" in result["menu_options"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "copy_pages"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"source": source.entry_id, "replace": True})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "save"})
    pages = target.options["pages"]
    assert [p["name"] for p in pages] == ["Luce"] and pages[0]["id"] != "aa"
    await hass.async_block_till_done()
