"""Unit tests for the page logic (no Home Assistant needed)."""

from custom_components.smartknob.pages import (
    EntitySnapshot,
    ascii_text,
    build_page,
    position_from_state,
    press_command,
    rotate_command,
)


def snap(state, **attrs):
    return EntitySnapshot(state, attrs)


def test_light():
    page = {"id": "p1", "type": "light", "name": "Luce sala", "entity_id": "light.sala"}
    st = snap("on", brightness=128, friendly_name="Sala")
    built = build_page(page, {"light.sala": st}, "it")
    assert built["min"] == 0 and built["max"] == 20
    assert built["position"] == 10
    assert built["fmt"] == {"scale": 5, "suffix": "%", "zero": "OFF"}
    assert built["subtitle"] == "Acceso"
    cmd = rotate_command(page, st, 9)
    assert (cmd.domain, cmd.service, cmd.data) == ("light", "turn_on", {"brightness_pct": 45})
    assert rotate_command(page, st, 0).service == "turn_off"
    assert position_from_state(page, snap("off", brightness=None)) == 0
    assert position_from_state(page, snap("on", brightness=2)) == 1
    assert position_from_state(page, snap("on")) == 20
    assert position_from_state(page, snap("unavailable")) is None
    assert press_command(page, st, 3).service == "toggle"


def test_climate():
    page = {"id": "c", "type": "climate", "name": "Termostato", "entity_id": "climate.casa"}
    st = snap("heat", temperature=20.5, current_temperature=19.8, min_temp=7, max_temp=30, target_temp_step=0.5)
    built = build_page(page, {"climate.casa": st}, "it")
    assert (built["min"], built["max"], built["position"]) == (14, 60, 41)
    assert built["fmt"] == {"scale": 0.5, "dec": 1}
    assert built["subtitle"] == "Ora 19.8 C"
    assert rotate_command(page, st, 43).data == {"temperature": 21.5}
    assert press_command(page, st, 43).service == "turn_off"
    assert press_command(page, snap("off"), 43).service == "turn_on"


def test_volume_cover_fan_number():
    vol = {"id": "v", "type": "media_volume", "entity_id": "media_player.tv"}
    assert position_from_state(vol, snap("playing", volume_level=0.34)) == 17
    assert rotate_command(vol, None, 20).data == {"volume_level": 0.4}
    cover = {"id": "c", "type": "cover", "entity_id": "cover.sala"}
    assert position_from_state(cover, snap("open", current_position=62)) == 12
    assert press_command(cover, snap("opening"), 0).service == "stop_cover"
    assert press_command(cover, snap("open"), 0).service == "toggle"
    fan = {"id": "f", "type": "fan", "entity_id": "fan.x"}
    st = snap("on", percentage=66, percentage_step=33.33)
    assert position_from_state(fan, st) == 2
    assert rotate_command(fan, st, 3).data == {"percentage": 99}
    num = {"id": "n", "type": "number", "entity_id": "input_number.x"}
    st = snap("2.5", min=0, max=10, step=0.5, unit_of_measurement="h")
    built = build_page(num, {"input_number.x": st}, "en")
    assert (built["min"], built["max"], built["position"], built["subtitle"]) == (0, 20, 5, "h")
    cmd = rotate_command(num, st, 6)
    assert (cmd.domain, cmd.data) == ("input_number", {"value": 3.0})


def test_scenes_and_names():
    page = {"id": "s", "type": "scenes", "name": "Serata", "entities": ["scene.cena", "script.film", "automation.notte"]}
    states = {"scene.cena": snap("scening", friendly_name="Cena è pronta"), "script.film": None, "automation.notte": None}
    built = build_page(page, states, "it")
    assert built["fmt"]["labels"] == ["Cena e pronta", "Film", "Notte"]
    assert built["max"] == 2 and "position" not in built
    assert rotate_command(page, None, 1) is None
    assert press_command(page, None, 1).entity_id == "script.film"
    assert press_command(page, None, 2).service == "trigger"
    assert ascii_text("Luminosità più alta", 31) == "Luminosita piu alta"


def test_switch_missing_entity():
    page = {"id": "w", "type": "switch", "name": "Presa", "entity_id": "switch.presa"}
    built = build_page(page, {"switch.presa": None}, "it")
    assert built["subtitle"] == "Entita non trovata"
    assert built["fmt"] == {"labels": ["OFF", "ON"]}
    assert rotate_command(page, None, 1).service == "turn_on"
