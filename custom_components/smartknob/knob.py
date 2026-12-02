"""Runtime object for one SmartKnob: connection, pages and state sync."""

from __future__ import annotations

from collections.abc import Callable
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store

from .client import KnobClient
from .const import CONF_KEY, CONF_KNOB_ID, CONF_PAGES, DOMAIN, EVENT_PAGE_CHANGED, EVENT_PRESS
from .pages import EntitySnapshot, build_page, page_entities, press_command, rotate_command

_LOGGER = logging.getLogger(__name__)

DEFAULT_SETTINGS: dict[str, Any] = {
    "led_brightness": 255,
    "display_brightness": 255,
    "auto_brightness": True,
    "detent_scale": 1.0,
}


class SmartKnob:
    """One paired knob."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, port: int | None = None) -> None:
        self.hass = hass
        self.entry = entry
        self.knob_id: str = entry.data[CONF_KNOB_ID]
        self.virtual: bool = bool(entry.data.get("virtual"))
        self.pages: list[dict[str, Any]] = list(entry.options.get(CONF_PAGES, []))
        self.hello: dict[str, Any] = {"fw": entry.data.get("fw")}
        self.connected = False
        self.page_index = 0
        self.status: dict[str, Any] = {}
        self.settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.ota_progress: int | None = None
        self.ota_error: str | None = None
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{self.knob_id}")
        self._listeners: list[Callable[[], None]] = []
        self._event_listeners: list[Callable[[str, dict[str, Any]], None]] = []
        self._unsub_state: Callable[[], None] | None = None
        self.client = KnobClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            port or entry.data[CONF_PORT],
            entry.data[CONF_KEY],
            self._on_message,
            self._on_connection_change,
        )

    # ------------------------------------------------------------------ lifecycle

    async def async_start(self) -> None:
        stored = await self._store.async_load()
        if stored:
            self.settings.update(stored.get("settings", {}))
        entities = sorted({e for page in self.pages for e in page_entities(page)})
        if entities:
            self._unsub_state = async_track_state_change_event(self.hass, entities, self._on_state_change)
        self.client.start(lambda coro: self.entry.async_create_background_task(self.hass, coro, f"smartknob {self.knob_id}"))

    async def async_stop(self) -> None:
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        await self.client.stop()

    # ------------------------------------------------------------------ listeners

    @callback
    def async_add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def async_add_event_listener(self, cb: Callable[[str, dict[str, Any]], None]) -> Callable[[], None]:
        self._event_listeners.append(cb)
        return lambda: self._event_listeners.remove(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    @callback
    def _fire(self, event_type: str, data: dict[str, Any]) -> None:
        for cb in list(self._event_listeners):
            cb(event_type, data)

    # ------------------------------------------------------------------ helpers

    @property
    def firmware_version(self) -> str | None:
        return self.hello.get("fw")

    @property
    def page_names(self) -> list[str]:
        return [p.get("name") or p["id"] for p in self.pages]

    def _states(self, page: dict[str, Any]) -> dict[str, EntitySnapshot | None]:
        return {e: EntitySnapshot.from_state(self.hass.states.get(e)) for e in page_entities(page)}

    def _build(self, page: dict[str, Any]) -> dict[str, Any]:
        return build_page(page, self._states(page), self.hass.config.language)

    def _page_by_id(self, page_id: str | None) -> dict[str, Any] | None:
        return next((p for p in self.pages if p["id"] == page_id), None)

    async def _call(self, cmd) -> None:
        if cmd is None:
            return
        try:
            await self.hass.services.async_call(
                cmd.domain, cmd.service, cmd.data, target={"entity_id": cmd.entity_id}, blocking=False
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("SmartKnob %s: %s.%s on %s failed: %s", self.knob_id, cmd.domain, cmd.service, cmd.entity_id, err)

    # ------------------------------------------------------------------ knob -> HA

    async def _on_connection_change(self, connected: bool, hello: dict[str, Any]) -> None:
        self.connected = connected
        if connected:
            self.hello = hello
            self.ota_progress = None
            await self.client.send({"type": "settings", **self.settings})
            await self.async_send_pages()
            if not self.virtual and hello.get("fw") and hello.get("fw") != self.entry.data.get("fw"):
                self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "fw": hello["fw"]})
        elif self.client.auth_failed:
            # The knob forgot the pairing (10 s long press): ask the user to pair again
            self.entry.async_start_reauth(self.hass)
        self._notify()

    async def _on_message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "input":
            page = self._page_by_id(msg.get("page"))
            if page is not None:
                st = EntitySnapshot.from_state(self.hass.states.get(page.get("entity_id") or ""))
                await self._call(rotate_command(page, st, int(msg.get("position", 0))))
        elif kind == "press":
            page = self._page_by_id(msg.get("page"))
            if page is not None:
                st = EntitySnapshot.from_state(self.hass.states.get(page.get("entity_id") or ""))
                self._fire(EVENT_PRESS, {"page": page.get("name"), "position": msg.get("position")})
                await self._call(press_command(page, st, int(msg.get("position", 0))))
        elif kind == "page":
            index = int(msg.get("index", 0))
            if index != self.page_index:
                self.page_index = index
                if 0 <= index < len(self.pages):
                    self._fire(EVENT_PAGE_CHANGED, {"page": self.pages[index].get("name"), "index": index})
                self._notify()
        elif kind == "status":
            self.status = msg
            index = int(msg.get("page", self.page_index))
            if index != self.page_index:
                self.page_index = index
            self._notify()
        elif kind == "ota_progress":
            self.ota_progress = int(msg.get("percent", 0))
            self._notify()
        elif kind == "ota_failed":
            self.ota_progress = None
            self.ota_error = msg.get("error")
            _LOGGER.error("SmartKnob %s firmware update failed: %s", self.knob_id, self.ota_error)
            self._notify()

    # ------------------------------------------------------------------ HA -> knob

    async def async_send_pages(self) -> None:
        pages = [self._build(p) for p in self.pages]
        await self.client.send({"type": "pages", "pages": pages})

    @callback
    def _on_state_change(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        for page in self.pages:
            if entity_id in page_entities(page):
                built = self._build(page)
                msg = {"type": "page_state", "page": built.pop("id"), **built}
                self.entry.async_create_task(self.hass, self.client.send(msg))

    async def async_set_page(self, index: int) -> None:
        if 0 <= index < len(self.pages):
            await self.client.send({"type": "set_page", "index": index})

    async def async_set_setting(self, key: str, value: Any) -> None:
        self.settings[key] = value
        await self._store.async_save({"settings": self.settings})
        await self.client.send({"type": "settings", key: value})
        self._notify()

    async def async_start_ota(self, url: str, size: int, md5: str) -> None:
        self.ota_error = None
        self.ota_progress = 0
        self._notify()
        if not await self.client.send({"type": "ota", "url": url, "size": size, "md5": md5}):
            self.ota_progress = None
            self._notify()
            raise HomeAssistantError("SmartKnob not connected")
