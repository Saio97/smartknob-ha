"""Translate page configurations and Home Assistant states into knob pages and back.

A page config (stored in the config entry options) looks like:
    {"id": "a1b2c3d4", "type": "light", "name": "Luce sala", "entity_id": "light.sala",
     "step": 5, "hue": 30}
Scene pages use "entities": ["scene.cena", "script.film"] instead of "entity_id".

This module has no side effects so it can be unit tested without a running Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any
import unicodedata

from .const import (
    MAX_LABELS,
    PAGE_CLIMATE,
    PAGE_COVER,
    PAGE_FAN,
    PAGE_HUES,
    PAGE_LIGHT,
    PAGE_NUMBER,
    PAGE_SCENES,
    PAGE_SWITCH,
    PAGE_VOLUME,
)

UNAVAILABLE_STATES = ("unavailable", "unknown")
ON_STATES = ("on", "open", "playing", "home", "heat", "cool", "heat_cool", "auto", "dry", "fan_only")

_TEXTS = {
    "it": {
        "on": "Acceso", "off": "Spento", "playing": "In riproduzione", "paused": "In pausa",
        "idle": "Inattivo", "standby": "Standby", "open": "Aperta", "closed": "Chiusa",
        "opening": "In apertura", "closing": "In chiusura", "heat": "Riscaldamento",
        "cool": "Raffrescamento", "heat_cool": "Auto", "auto": "Auto", "dry": "Deumidifica",
        "fan_only": "Ventilazione", "unavailable": "Non disponibile", "unknown": "Sconosciuto",
        "missing": "Entita non trovata", "now": "Ora", "press_to_run": "Premi per attivare",
    },
    "en": {
        "on": "On", "off": "Off", "playing": "Playing", "paused": "Paused", "idle": "Idle",
        "standby": "Standby", "open": "Open", "closed": "Closed", "opening": "Opening",
        "closing": "Closing", "heat": "Heating", "cool": "Cooling", "heat_cool": "Auto",
        "auto": "Auto", "dry": "Dry", "fan_only": "Fan", "unavailable": "Unavailable",
        "unknown": "Unknown", "missing": "Entity not found", "now": "Now",
        "press_to_run": "Press to run",
    },
}


@dataclass
class EntitySnapshot:
    """Minimal view of a Home Assistant State (easy to build in tests)."""

    state: str
    attributes: dict[str, Any]

    @classmethod
    def from_state(cls, state: Any | None) -> EntitySnapshot | None:
        if state is None:
            return None
        return cls(state.state, dict(state.attributes))

    def attr(self, name: str) -> float | None:
        value = self.attributes.get(name)
        if value is None:
            return None
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    @property
    def unavailable(self) -> bool:
        return self.state in UNAVAILABLE_STATES


@dataclass
class KnobCommand:
    """A Home Assistant service call."""

    domain: str
    service: str
    entity_id: str
    data: dict[str, Any]


def ascii_text(text: str, max_len: int) -> str:
    """The knob fonts only have ASCII: strip accents and other characters."""
    normalized = unicodedata.normalize("NFKD", text or "")
    out = "".join(c for c in normalized if 32 <= ord(c) < 127)
    return out[:max_len].strip()


def tr(lang: str, key: str) -> str:
    texts = _TEXTS.get((lang or "en")[:2], _TEXTS["en"])
    return texts.get(key, key)


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _pct_steps(step: float) -> int:
    return round(100 / _clamp(step, 1, 50))


def _width_for(positions: int, total: float, lo: float = 3, hi: float = 30) -> float:
    return round(_clamp(total / max(positions, 1), lo, hi), 2)


def _decimals(step: float) -> int:
    if step >= 1 or step <= 0:
        return 0
    if step >= 0.1:
        return 1
    return 2


def page_step(page: dict[str, Any], st: EntitySnapshot | None) -> float:
    """Step size in the entity's unit."""
    configured = page.get("step")
    if configured:
        return float(configured)
    kind = page["type"]
    if kind in (PAGE_LIGHT, PAGE_COVER):
        return 5
    if kind == PAGE_VOLUME:
        return 2
    if kind == PAGE_FAN:
        value = st.attr("percentage_step") if st else None
        return _clamp(value or 10, 1, 50)
    if kind == PAGE_CLIMATE:
        value = st.attr("target_temp_step") if st else None
        return value or 0.5
    if kind == PAGE_NUMBER:
        value = st.attr("step") if st else None
        return value if value and value > 0 else 1
    return 1


def _scene_entities(page: dict[str, Any]) -> list[str]:
    return list(page.get("entities") or [])[:MAX_LABELS]


def page_entities(page: dict[str, Any]) -> list[str]:
    """Entities whose state affects the page."""
    if page["type"] == PAGE_SCENES:
        return _scene_entities(page)
    return [page["entity_id"]] if page.get("entity_id") else []


def knob_params(page: dict[str, Any], st: EntitySnapshot | None) -> dict[str, Any]:
    """Range and haptics of the page."""
    kind = page["type"]
    step = page_step(page, st)
    if kind in (PAGE_LIGHT, PAGE_COVER):
        n = _pct_steps(step)
        return {"min": 0, "max": n, "width": _width_for(n, 240), "detent": 1.0 if step >= 10 else 0.6, "endstop": 1, "snap": 1.1}
    if kind == PAGE_SWITCH:
        return {"min": 0, "max": 1, "width": 60, "detent": 1, "endstop": 1, "snap": 0.55}
    if kind == PAGE_VOLUME:
        n = _pct_steps(step)
        return {"min": 0, "max": n, "width": _width_for(n, 270), "detent": 0.3, "endstop": 1, "snap": 1.1}
    if kind == PAGE_FAN:
        n = _pct_steps(step)
        return {"min": 0, "max": n, "width": _width_for(n, 240), "detent": 1.0, "endstop": 1, "snap": 1.1}
    if kind == PAGE_CLIMATE:
        lo = round(((st.attr("min_temp") if st else None) or 7) / step)
        hi = round(((st.attr("max_temp") if st else None) or 35) / step)
        return {"min": lo, "max": max(hi, lo + 1), "width": 7, "detent": 1.2, "endstop": 1, "snap": 1.1}
    if kind == PAGE_NUMBER:
        mn = st.attr("min") if st else None
        mx = st.attr("max") if st else None
        lo = round((mn if mn is not None else 0) / step)
        hi = max(round((mx if mx is not None else 100) / step), lo + 1)
        return {"min": lo, "max": hi, "width": _width_for(hi - lo, 270, 2), "detent": 0.5, "endstop": 1, "snap": 1.1}
    if kind == PAGE_SCENES:
        n = max(len(_scene_entities(page)) - 1, 0)
        return {"min": 0, "max": n, "width": 30, "detent": 1.5, "endstop": 1, "snap": 1.1}
    raise ValueError(f"Unknown page type {kind}")


def value_format(page: dict[str, Any], st: EntitySnapshot | None, states: dict[str, EntitySnapshot | None] | None = None) -> dict[str, Any]:
    """How the knob shows the value of a position."""
    kind = page["type"]
    step = page_step(page, st)
    if kind in (PAGE_LIGHT, PAGE_FAN):
        return {"scale": step, "suffix": "%", "zero": "OFF"}
    if kind == PAGE_COVER:
        return {"scale": step, "suffix": "%"}
    if kind == PAGE_SWITCH:
        return {"labels": ["OFF", "ON"]}
    if kind == PAGE_VOLUME:
        return {"scale": step}
    if kind in (PAGE_CLIMATE, PAGE_NUMBER):
        return {"scale": step, "dec": _decimals(step)}
    if kind == PAGE_SCENES:
        labels = []
        for entity_id in _scene_entities(page):
            snap = (states or {}).get(entity_id)
            name = snap.attributes.get("friendly_name") if snap else None
            labels.append(ascii_text(name or entity_id.split(".", 1)[-1].replace("_", " ").title(), 15))
        return {"labels": labels}
    return {}


def position_from_state(page: dict[str, Any], st: EntitySnapshot | None) -> int | None:
    """Knob position matching the entity state, or None if it can't be derived."""
    if st is None or st.unavailable:
        return None
    kind = page["type"]
    step = page_step(page, st)
    if kind == PAGE_LIGHT:
        n = _pct_steps(step)
        if st.state == "off":
            return 0
        brightness = st.attr("brightness")
        if brightness is None:
            return n  # on, not dimmable
        return int(_clamp(round(brightness / 255 * 100 / step), 1, n))
    if kind == PAGE_SWITCH:
        return 1 if st.state in ON_STATES else 0
    if kind == PAGE_VOLUME:
        volume = st.attr("volume_level")
        return None if volume is None else round(volume * 100 / step)
    if kind == PAGE_COVER:
        pos = st.attr("current_position")
        return None if pos is None else round(pos / step)
    if kind == PAGE_FAN:
        if st.state == "off":
            return 0
        pct = st.attr("percentage")
        return None if pct is None else round(pct / step)
    if kind == PAGE_CLIMATE:
        temp = st.attr("temperature")
        return None if temp is None else round(temp / step)
    if kind == PAGE_NUMBER:
        try:
            return round(float(st.state) / step)
        except ValueError:
            return None
    return None


def subtitle(page: dict[str, Any], st: EntitySnapshot | None, lang: str) -> str:
    """Text under the value."""
    kind = page["type"]
    if kind == PAGE_SCENES:
        return tr(lang, "press_to_run")
    if st is None:
        return tr(lang, "missing")
    if st.unavailable:
        return tr(lang, st.state)
    if kind == PAGE_CLIMATE and st.state != "off":
        current = st.attr("current_temperature")
        if current is not None:
            return f"{tr(lang, 'now')} {current:.1f} C"
    if kind == PAGE_NUMBER:
        unit = st.attributes.get("unit_of_measurement") or ""
        return ascii_text(unit, 39)
    return ascii_text(tr(lang, st.state), 39)


def build_page(page: dict[str, Any], states: dict[str, EntitySnapshot | None], lang: str) -> dict[str, Any]:
    """Full page message for the knob."""
    st = states.get(page.get("entity_id")) if page.get("entity_id") else None
    msg = {
        "id": page["id"],
        "name": ascii_text(page.get("name") or "", 31),
        "hue": int(page.get("hue") if page.get("hue") is not None else PAGE_HUES.get(page["type"], 0)) & 0xFF,
        **knob_params(page, st),
        "fmt": value_format(page, st, states),
        "subtitle": subtitle(page, st, lang),
    }
    position = position_from_state(page, st)
    if position is not None:
        msg["position"] = position
    return msg


def rotate_command(page: dict[str, Any], st: EntitySnapshot | None, position: int) -> KnobCommand | None:
    """Service call for a new knob position."""
    kind = page["type"]
    entity_id = page.get("entity_id")
    step = page_step(page, st)
    if kind == PAGE_LIGHT:
        pct = int(_clamp(position * step, 0, 100))
        if pct <= 0:
            return KnobCommand("light", "turn_off", entity_id, {})
        return KnobCommand("light", "turn_on", entity_id, {"brightness_pct": pct})
    if kind == PAGE_SWITCH:
        return KnobCommand("homeassistant", "turn_on" if position > 0 else "turn_off", entity_id, {})
    if kind == PAGE_VOLUME:
        return KnobCommand("media_player", "volume_set", entity_id, {"volume_level": round(_clamp(position * step / 100, 0, 1), 3)})
    if kind == PAGE_COVER:
        return KnobCommand("cover", "set_cover_position", entity_id, {"position": int(_clamp(position * step, 0, 100))})
    if kind == PAGE_FAN:
        return KnobCommand("fan", "set_percentage", entity_id, {"percentage": int(_clamp(position * step, 0, 100))})
    if kind == PAGE_CLIMATE:
        return KnobCommand("climate", "set_temperature", entity_id, {"temperature": round(position * step, 2)})
    if kind == PAGE_NUMBER:
        return KnobCommand(entity_id.split(".", 1)[0], "set_value", entity_id, {"value": round(position * step, 6)})
    return None


def press_command(page: dict[str, Any], st: EntitySnapshot | None, position: int) -> KnobCommand | None:
    """Service call for a short press."""
    kind = page["type"]
    entity_id = page.get("entity_id")
    if kind == PAGE_LIGHT:
        return KnobCommand("light", "toggle", entity_id, {})
    if kind == PAGE_SWITCH:
        return KnobCommand("homeassistant", "toggle", entity_id, {})
    if kind == PAGE_VOLUME:
        return KnobCommand("media_player", "media_play_pause", entity_id, {})
    if kind == PAGE_COVER:
        if st is not None and st.state in ("opening", "closing"):
            return KnobCommand("cover", "stop_cover", entity_id, {})
        return KnobCommand("cover", "toggle", entity_id, {})
    if kind == PAGE_FAN:
        return KnobCommand("fan", "toggle", entity_id, {})
    if kind == PAGE_CLIMATE:
        return KnobCommand("climate", "turn_on" if st is not None and st.state == "off" else "turn_off", entity_id, {})
    if kind == PAGE_SCENES:
        entities = _scene_entities(page)
        if not entities:
            return None
        target = entities[int(_clamp(position, 0, len(entities) - 1))]
        if target.startswith("automation."):
            return KnobCommand("automation", "trigger", target, {})
        return KnobCommand("homeassistant", "turn_on", target, {})
    return None
