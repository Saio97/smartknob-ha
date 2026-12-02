"""Config flow (discovery + PIN pairing) and options flow (pages) for SmartKnob."""

from __future__ import annotations

import colorsys
from collections.abc import Mapping
import logging
import secrets
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    ColorRGBSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .client import CannotConnect, InvalidAuth, KnobConnection
from .const import (
    CONF_KEY,
    CONF_KNOB_ID,
    CONF_PAGES,
    CONF_VIRTUAL,
    DEFAULT_PORT,
    DOMAIN,
    MAX_PAGES,
    PAGE_DOMAINS,
    PAGE_HUES,
    PAGE_SCENES,
    PAGE_SWITCH,
    PAGE_TYPES,
    PROTOCOL_VERSION,
)

_LOGGER = logging.getLogger(__name__)

CONF_PIN = "pin"
CONF_TYPE = "type"
CONF_ENTITY = "entity_id"
CONF_ENTITIES = "entities"
CONF_STEP = "step"
CONF_COLOR = "color"
CONF_PAGE = "page"
CONF_POSITION = "position"


def hue_to_rgb(hue: int) -> list[int]:
    r, g, b = colorsys.hsv_to_rgb((hue & 0xFF) / 255, 1, 1)
    return [round(r * 255), round(g * 255), round(b * 255)]


def rgb_to_hue(rgb: list[int]) -> int:
    h, _, _ = colorsys.rgb_to_hsv(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255)
    return round(h * 255) & 0xFF


class SmartKnobConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a SmartKnob: find it, then pair with the PIN shown on its display."""

    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._port: int = DEFAULT_PORT
        self._knob_id: str | None = None
        self._fw: str | None = None
        self._conn: KnobConnection | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SmartKnobOptionsFlow()

    # ------------------------------------------------------------------ discovery

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        knob_id = discovery_info.properties.get("id")
        if not knob_id:
            return self.async_abort(reason="not_smartknob")
        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        self._knob_id = knob_id
        self._fw = discovery_info.properties.get("fw")
        await self.async_set_unique_id(knob_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self._host, CONF_PORT: self._port})
        self.context["title_placeholders"] = {"name": f"SmartKnob {knob_id}"}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"id": self._knob_id or "", "host": self._host or ""},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["manual", "virtual"])

    async def async_step_virtual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A simulated knob inside Home Assistant, with a sidebar panel."""
        if user_input is not None:
            knob_id = "virt" + secrets.token_hex(2)
            await self.async_set_unique_id(knob_id)
            name = (user_input.get(CONF_NAME) or "").strip() or "SmartKnob virtuale"
            return self.async_create_entry(
                title=name,
                data={CONF_HOST: "127.0.0.1", CONF_PORT: 0, CONF_KNOB_ID: knob_id, CONF_KEY: secrets.token_hex(16), CONF_VIRTUAL: True},
                options={CONF_PAGES: []},
            )
        return self.async_show_form(step_id="virtual", data_schema=vol.Schema({vol.Optional(CONF_NAME): str}))

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            self._port = user_input[CONF_PORT]
            try:
                hello = await self._connect()
            except CannotConnect:
                errors["base"] = "cannot_connect"
            else:
                self._knob_id = hello["id"]
                self._fw = hello.get("fw")
                await self.async_set_unique_id(self._knob_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: self._host, CONF_PORT: self._port})
                return await self.async_step_pair()
        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=self._host or vol.UNDEFINED): str,
                    vol.Required(CONF_PORT, default=self._port): int,
                }
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------ pairing

    async def _connect(self) -> dict[str, Any]:
        if self._conn is not None and self._conn.connected:
            return self._conn.hello
        assert self._host is not None
        self._conn = KnobConnection(async_get_clientsession(self.hass), self._host, self._port)
        hello = await self._conn.connect()
        if hello.get("proto", PROTOCOL_VERSION) > PROTOCOL_VERSION:
            _LOGGER.warning("SmartKnob firmware uses a newer protocol (%s); update the integration", hello.get("proto"))
        return hello

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            key = secrets.token_hex(16)
            try:
                assert self._conn is not None
                await self._conn.pair(str(user_input[CONF_PIN]), key)
            except InvalidAuth:
                errors["base"] = "invalid_pin"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            else:
                await self._close()
                data = {
                    CONF_HOST: self._host,
                    CONF_PORT: self._port,
                    CONF_KNOB_ID: self._knob_id,
                    CONF_KEY: key,
                    "fw": self._fw,
                }
                if self.source == "reauth":
                    return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=data)
                return self.async_create_entry(title=f"SmartKnob {self._knob_id}", data=data, options={CONF_PAGES: []})

        # (Re)start pairing: the knob shows a new PIN on its display
        try:
            await self._connect()
            await self._conn.pair_start()  # type: ignore[union-attr]
        except CannotConnect:
            await self._close()
            return self.async_abort(reason="cannot_connect")

        return self.async_show_form(
            step_id="pair",
            data_schema=vol.Schema({vol.Required(CONF_PIN): str}),
            errors=errors,
            description_placeholders={"id": self._knob_id or ""},
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._host = entry_data[CONF_HOST]
        self._port = entry_data[CONF_PORT]
        self._knob_id = entry_data[CONF_KNOB_ID]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(step_id="reauth_confirm", description_placeholders={"id": self._knob_id or ""})

    async def _close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @callback
    def async_remove(self) -> None:
        if self._conn is not None:
            self.hass.async_create_task(self._close())


class SmartKnobOptionsFlow(OptionsFlow):
    """Manage the pages of a knob."""

    def __init__(self) -> None:
        self._pages: list[dict[str, Any]] | None = None
        self._editing: dict[str, Any] | None = None
        self._new_type: str | None = None

    @property
    def pages(self) -> list[dict[str, Any]]:
        if self._pages is None:
            self._pages = [dict(p) for p in self.config_entry.options.get(CONF_PAGES, [])]
        return self._pages

    def _page_options(self) -> list[SelectOptionDict]:
        return [SelectOptionDict(value=p["id"], label=f"{i + 1}. {p.get('name') or p['id']}") for i, p in enumerate(self.pages)]

    def _summary(self) -> str:
        if not self.pages:
            return "-"
        return "\n".join(f"{i + 1}. {p.get('name')} ({p['type']})" for i, p in enumerate(self.pages))

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menu = []
        if len(self.pages) < MAX_PAGES:
            menu.append("add_page")
        if self.pages:
            menu += ["edit_page", "move_page", "remove_page"]
        if self._other_knobs():
            menu.append("copy_pages")
        menu.append("save")
        return self.async_show_menu(step_id="init", menu_options=menu, description_placeholders={"pages": self._summary()})

    async def async_step_save(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, CONF_PAGES: self.pages})

    # ---- add / edit

    async def async_step_add_page(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._new_type = user_input[CONF_TYPE]
            self._editing = None
            return await self.async_step_page_details()
        return self.async_show_form(
            step_id="add_page",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TYPE): SelectSelector(
                        SelectSelectorConfig(options=PAGE_TYPES, translation_key="page_type", mode=SelectSelectorMode.LIST)
                    )
                }
            ),
        )

    async def async_step_edit_page(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._editing = next(p for p in self.pages if p["id"] == user_input[CONF_PAGE])
            self._new_type = self._editing["type"]
            return await self.async_step_page_details()
        return self.async_show_form(
            step_id="edit_page",
            data_schema=vol.Schema({vol.Required(CONF_PAGE): SelectSelector(SelectSelectorConfig(options=self._page_options()))}),
        )

    async def async_step_page_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        kind = self._new_type
        assert kind is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            page = self._editing if self._editing is not None else {"id": secrets.token_hex(4), "type": kind}
            if kind == PAGE_SCENES:
                entities = user_input.get(CONF_ENTITIES) or []
                if not entities:
                    errors[CONF_ENTITIES] = "no_entities"
                page[CONF_ENTITIES] = entities[:8]
                page.pop(CONF_ENTITY, None)
            else:
                page[CONF_ENTITY] = user_input[CONF_ENTITY]
            name = (user_input.get(CONF_NAME) or "").strip()
            if not name:
                first = page.get(CONF_ENTITY) or (page.get(CONF_ENTITIES) or [""])[0]
                st = self.hass.states.get(first) if first else None
                name = st.name if st else kind
            page[CONF_NAME] = name
            page[CONF_STEP] = user_input.get(CONF_STEP) or None
            color = user_input.get(CONF_COLOR)
            page["hue"] = rgb_to_hue(color) if color else PAGE_HUES[kind]
            if not errors:
                if self._editing is None:
                    self.pages.append(page)
                self._editing = None
                return await self.async_step_init()

        fields: dict[Any, Any] = {}
        if kind == PAGE_SCENES:
            fields[vol.Required(CONF_ENTITIES)] = EntitySelector(EntitySelectorConfig(domain=PAGE_DOMAINS[kind], multiple=True))
        else:
            fields[vol.Required(CONF_ENTITY)] = EntitySelector(EntitySelectorConfig(domain=PAGE_DOMAINS[kind]))
        fields[vol.Optional(CONF_NAME)] = str
        if kind not in (PAGE_SWITCH, PAGE_SCENES):
            fields[vol.Optional(CONF_STEP)] = NumberSelector(NumberSelectorConfig(min=0.01, max=50, step="any", mode=NumberSelectorMode.BOX))
        fields[vol.Optional(CONF_COLOR)] = ColorRGBSelector()
        schema = vol.Schema(fields)

        current = self._editing or {}
        suggested = {
            CONF_ENTITY: current.get(CONF_ENTITY),
            CONF_ENTITIES: current.get(CONF_ENTITIES),
            CONF_NAME: current.get(CONF_NAME),
            CONF_STEP: current.get(CONF_STEP),
            CONF_COLOR: hue_to_rgb(current.get("hue", PAGE_HUES[kind])),
        }
        if user_input is not None:
            suggested.update(user_input)
        return self.async_show_form(
            step_id="page_details",
            data_schema=self.add_suggested_values_to_schema(schema, {k: v for k, v in suggested.items() if v is not None}),
            errors=errors,
        )

    # ---- copy from another knob (e.g. from the virtual one to the real one)

    def _other_knobs(self) -> list[ConfigEntry]:
        return [
            e for e in self.hass.config_entries.async_entries(DOMAIN)
            if e.entry_id != self.config_entry.entry_id and e.options.get(CONF_PAGES)
        ]

    async def async_step_copy_pages(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        others = self._other_knobs()
        if user_input is not None:
            source = next(e for e in others if e.entry_id == user_input["source"])
            copied = [{**p, "id": secrets.token_hex(4)} for p in source.options[CONF_PAGES]]
            if user_input.get("replace", True):
                self._pages = copied[:MAX_PAGES]
            else:
                self._pages = (self.pages + copied)[:MAX_PAGES]
            return await self.async_step_init()
        return self.async_show_form(
            step_id="copy_pages",
            data_schema=vol.Schema(
                {
                    vol.Required("source"): SelectSelector(
                        SelectSelectorConfig(options=[SelectOptionDict(value=e.entry_id, label=e.title) for e in others])
                    ),
                    vol.Required("replace", default=True): bool,
                }
            ),
        )

    # ---- move / remove

    async def async_step_move_page(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            page = next(p for p in self.pages if p["id"] == user_input[CONF_PAGE])
            self.pages.remove(page)
            index = int(user_input[CONF_POSITION]) - 1
            self.pages.insert(max(0, min(index, len(self.pages))), page)
            return await self.async_step_init()
        return self.async_show_form(
            step_id="move_page",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PAGE): SelectSelector(SelectSelectorConfig(options=self._page_options())),
                    vol.Required(CONF_POSITION, default=1): NumberSelector(
                        NumberSelectorConfig(min=1, max=len(self.pages), step=1, mode=NumberSelectorMode.BOX)
                    ),
                }
            ),
        )

    async def async_step_remove_page(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            remove = set(user_input[CONF_PAGE])
            self._pages = [p for p in self.pages if p["id"] not in remove]
            return await self.async_step_init()
        return self.async_show_form(
            step_id="remove_page",
            data_schema=vol.Schema(
                {vol.Required(CONF_PAGE): SelectSelector(SelectSelectorConfig(options=self._page_options(), multiple=True))}
            ),
        )
