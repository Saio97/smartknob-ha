"""End-to-end: Home Assistant <-> fake knob."""

from __future__ import annotations

import asyncio
from pathlib import Path
import shutil

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.smartknob.const import DOMAIN

PAGES = [
    {"id": "p1", "type": "light", "name": "Luce sala", "entity_id": "light.sala", "step": None, "hue": 30},
    {"id": "p2", "type": "scenes", "name": "Scene", "entities": ["scene.cena", "script.film"], "step": None, "hue": 220},
]


async def setup_knob(hass: HomeAssistant, fake_knob, pages=PAGES) -> MockConfigEntry:
    fake_knob.key = "k" * 32
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="a1b2c3",
        data={"host": "127.0.0.1", "port": fake_knob.port, "knob_id": "a1b2c3", "key": fake_knob.key, "fw": "0.1.0"},
        options={"pages": pages},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await fake_knob.wait_connected()
    await hass.async_block_till_done()
    return entry


async def settle(hass: HomeAssistant, until=lambda: True, timeout: float = 5) -> None:
    """Let messages from the fake knob reach Home Assistant."""
    async with asyncio.timeout(timeout):
        while True:
            await asyncio.sleep(0.02)
            await hass.async_block_till_done()
            if until():
                return


def eid(hass: HomeAssistant, platform: str, key: str) -> str:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"a1b2c3_{key}")


async def test_pages_and_control(hass: HomeAssistant, fake_knob) -> None:
    hass.config.language = "it"
    hass.states.async_set("light.sala", "on", {"brightness": 128, "friendly_name": "Sala"})
    hass.states.async_set("scene.cena", "scening", {"friendly_name": "Cena"})
    turn_on = async_mock_service(hass, "light", "turn_on")
    toggle = async_mock_service(hass, "light", "toggle")
    ha_turn_on = async_mock_service(hass, "homeassistant", "turn_on")

    await setup_knob(hass, fake_knob)

    settings = await fake_knob.wait_for("settings")
    assert settings["led_brightness"] == 255
    msg = await fake_knob.wait_for("pages")
    light, scenes = msg["pages"]
    assert light["position"] == 10 and light["name"] == "Luce sala" and light["max"] == 20
    assert scenes["fmt"]["labels"] == ["Cena", "Film"]

    # Rotation -> service call
    await fake_knob.send({"type": "input", "page": "p1", "position": 9})
    await settle(hass, lambda: turn_on)
    assert turn_on[-1].data == {"entity_id": "light.sala", "brightness_pct": 45}

    # State change in HA -> knob
    hass.states.async_set("light.sala", "off", {"brightness": None, "friendly_name": "Sala"})
    msg = await fake_knob.wait_for("page_state", page="p1")
    assert msg["position"] == 0 and msg["subtitle"] == "Spento"

    # Press -> toggle + event entity
    await fake_knob.send({"type": "press", "page": "p1", "position": 0})
    await settle(hass, lambda: toggle)
    assert len(toggle) == 1
    event_state = hass.states.get(eid(hass, "event", "action"))
    assert event_state.attributes["event_type"] == "press"
    assert event_state.attributes["page"] == "Luce sala"

    # Scenes page press
    await fake_knob.send({"type": "press", "page": "p2", "position": 1})
    await settle(hass, lambda: ha_turn_on)
    assert ha_turn_on[-1].data == {"entity_id": "script.film"}

    # Page change on the knob -> select entity; select -> knob
    select_id = eid(hass, "select", "page")
    assert hass.states.get(select_id).state == "1. Luce sala"
    await fake_knob.send({"type": "page", "index": 1, "page": "p2"})
    await settle(hass, lambda: hass.states.get(select_id).state == "2. Scene")
    assert hass.states.get(select_id).state == "2. Scene"
    await hass.services.async_call("select", "select_option", {"entity_id": select_id, "option": "1. Luce sala"}, blocking=True)
    assert (await fake_knob.wait_for("set_page"))["index"] == 0

    # Settings
    number_id = eid(hass, "number", "led_brightness")
    await hass.services.async_call("number", "set_value", {"entity_id": number_id, "value": 50}, blocking=True)
    assert (await fake_knob.wait_for("settings"))["led_brightness"] == 128
    switch_id = eid(hass, "switch", "auto_brightness")
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch_id}, blocking=True)
    assert (await fake_knob.wait_for("settings"))["auto_brightness"] is False


async def test_reconnect_and_options_reload(hass: HomeAssistant, fake_knob) -> None:
    hass.states.async_set("light.sala", "on", {"brightness": 255})
    entry = await setup_knob(hass, fake_knob)
    await fake_knob.wait_for("pages")

    # Knob reboots
    for ws in list(fake_knob._clients):  # noqa: SLF001
        await ws.close()
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    await fake_knob.wait_connected(timeout=10)
    await fake_knob.wait_for("pages", timeout=10)

    # Pages edited in the options flow -> reload -> new pages sent
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_page"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"type": "media_volume"})
    assert result["step_id"] == "page_details"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entity_id": "media_player.tv", "name": "Volume TV"})
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "move_page"})
    flow_pages = hass.config_entries.options._progress[result["flow_id"]].pages  # noqa: SLF001
    new_id = flow_pages[-1]["id"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"page": new_id, "position": 1})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "save"})
    assert result["type"] == "create_entry"
    assert [p["name"] for p in entry.options["pages"]] == ["Volume TV", "Luce sala", "Scene"]
    await hass.async_block_till_done()
    await fake_knob.wait_connected(timeout=10)
    msg = await fake_knob.wait_for("pages", timeout=10)
    assert [p["name"] for p in msg["pages"]] == ["Volume TV", "Luce sala", "Scene"]
    assert msg["pages"][0]["subtitle"] == "Entity not found"


async def test_firmware_update(hass: HomeAssistant, fake_knob, hass_client_no_auth, tmp_path: Path, request) -> None:
    fw_dir = Path(hass.config.path("smartknob_firmware"))
    fw_dir.mkdir(parents=True, exist_ok=True)
    fw_file = fw_dir / "smartknob-view-0.1.1.bin"
    fw_file.write_bytes(b"\xe9" + b"x" * 1000)
    request.addfinalizer(lambda: shutil.rmtree(fw_dir, ignore_errors=True))
    await hass.config.async_update(internal_url="http://192.168.1.10:8123")

    await setup_knob(hass, fake_knob)
    update_id = eid(hass, "update", "firmware")
    state = hass.states.get(update_id)
    assert state.state == "on"
    assert state.attributes["installed_version"] == "0.1.0"
    assert state.attributes["latest_version"] == "0.1.1"

    await hass.services.async_call("update", "install", {"entity_id": update_id}, blocking=True)
    msg = await fake_knob.wait_for("ota")
    assert msg["size"] == 1001
    assert msg["url"].startswith("http://192.168.1.10:8123/api/smartknob/firmware/")

    client = await hass_client_no_auth()
    resp = await client.get(msg["url"].replace("http://192.168.1.10:8123", ""))
    assert resp.status == 200
    assert len(await resp.read()) == 1001
    assert (await client.get("/api/smartknob/firmware/wrong")).status == 404

    await fake_knob.send({"type": "ota_progress", "percent": 40})
    await settle(hass, lambda: hass.states.get(update_id).attributes.get("update_percentage") == 40)
    state = hass.states.get(update_id)
    assert state.attributes["in_progress"] is True
    assert state.attributes["update_percentage"] == 40


async def test_reauth_when_knob_forgets_key(hass: HomeAssistant, fake_knob) -> None:
    entry = await setup_knob(hass, fake_knob)
    fake_knob.key = "different" * 4
    for ws in list(fake_knob._clients):  # noqa: SLF001
        await ws.close()
    for _ in range(100):
        await asyncio.sleep(0.05)
        await hass.async_block_till_done()
        flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if flows:
            break
    assert flows and flows[0]["context"]["source"] == "reauth"
    del entry
