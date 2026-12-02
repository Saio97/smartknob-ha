"""Constants for the SmartKnob integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "smartknob"

CONF_KNOB_ID: Final = "knob_id"
CONF_KEY: Final = "key"
CONF_PAGES: Final = "pages"
CONF_VIRTUAL: Final = "virtual"

DEFAULT_PORT: Final = 80
WS_PATH: Final = "/ws"
PROTOCOL_VERSION: Final = 1

ZEROCONF_TYPE: Final = "_smartknob._tcp.local."

# Page types
PAGE_LIGHT: Final = "light"
PAGE_SWITCH: Final = "switch"
PAGE_VOLUME: Final = "media_volume"
PAGE_CLIMATE: Final = "climate"
PAGE_COVER: Final = "cover"
PAGE_FAN: Final = "fan"
PAGE_NUMBER: Final = "number"
PAGE_SCENES: Final = "scenes"

PAGE_TYPES: Final = [
    PAGE_LIGHT,
    PAGE_SWITCH,
    PAGE_VOLUME,
    PAGE_CLIMATE,
    PAGE_COVER,
    PAGE_FAN,
    PAGE_NUMBER,
    PAGE_SCENES,
]

# Entity domains allowed for each page type
PAGE_DOMAINS: Final = {
    PAGE_LIGHT: ["light"],
    PAGE_SWITCH: ["switch", "light", "fan", "input_boolean", "automation", "media_player", "climate"],
    PAGE_VOLUME: ["media_player"],
    PAGE_CLIMATE: ["climate"],
    PAGE_COVER: ["cover"],
    PAGE_FAN: ["fan"],
    PAGE_NUMBER: ["input_number", "number"],
    PAGE_SCENES: ["scene", "script", "automation"],
}

# Default LED hue (0-255) per page type
PAGE_HUES: Final = {
    PAGE_LIGHT: 30,
    PAGE_SWITCH: 100,
    PAGE_VOLUME: 200,
    PAGE_CLIMATE: 0,
    PAGE_COVER: 140,
    PAGE_FAN: 120,
    PAGE_NUMBER: 170,
    PAGE_SCENES: 220,
}

MAX_PAGES: Final = 8
MAX_LABELS: Final = 8

EVENT_PRESS: Final = "press"
EVENT_PAGE_CHANGED: Final = "page_changed"

FIRMWARE_URL_PATH: Final = "/api/smartknob/firmware/{token}"
