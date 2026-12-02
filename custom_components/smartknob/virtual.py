"""A virtual SmartKnob that runs inside Home Assistant.

It speaks the same WebSocket protocol as the firmware (doc/ha_protocol.md) on a local port, so the
integration talks to it exactly like to a real knob. A sidebar panel shows its display and lets you
turn and press it, to set up pages before the hardware exists.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
import time
from typing import Any

from aiohttp import WSMsgType, web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

SEND_INTERVAL = 0.25  # like the firmware: at most 4 "input" messages per second
ECHO_SUPPRESS = 1.5  # ignore HA positions this long after the user turned the knob
PANEL_HTML = Path(__file__).parent / "panel" / "virtual_knob.html"
VIRTUAL_URL = "/api/smartknob/virtual/{token}"


def format_value(page: dict[str, Any], position: int) -> str:
    """Same rules as sk::formatValue in the firmware."""
    fmt = page.get("fmt") or {}
    labels = fmt.get("labels") or []
    if labels:
        i = max(0, min(position - page.get("min", 0), len(labels) - 1))
        return str(labels[i])
    value = position * float(fmt.get("scale", 1)) + float(fmt.get("offset", 0))
    if fmt.get("zero") and abs(value) < 1e-6:
        return str(fmt["zero"])
    return f"{value:.{int(fmt.get('dec', 0))}f}{fmt.get('suffix', '')}"


class VirtualKnob:
    """Knob simulator: WebSocket server for the integration + state for the panel."""

    def __init__(self, knob_id: str, key: str) -> None:
        self.knob_id = knob_id
        self.key = key
        self.port = 0
        # Stable across reloads/restarts, so an open panel keeps working; not guessable without the key
        self.ui_token = hashlib.sha256(f"smartknob-ui:{key}".encode()).hexdigest()[:32]
        self.pages: list[dict[str, Any]] = []
        self.page_index = 0
        self.settings: dict[str, Any] = {"led_brightness": 255, "display_brightness": 255, "auto_brightness": True, "detent_scale": 1.0}
        self._ha: web.WebSocketResponse | None = None
        self._ui_clients: set[web.WebSocketResponse] = set()
        self._runner: web.AppRunner | None = None
        self._last_local = 0.0
        self._last_send = 0.0
        self._sent_position: int | None = None
        self._send_task: asyncio.Task | None = None

    # ------------------------------------------------------------------ server

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/ws", self._handle_ha)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001

    async def stop(self) -> None:
        if self._send_task:
            self._send_task.cancel()
        for ws in list(self._ui_clients):
            await ws.close()
        if self._ha is not None:
            await self._ha.close()
        if self._runner:
            await self._runner.cleanup()

    async def _send(self, ws: web.WebSocketResponse | None, msg: dict[str, Any]) -> None:
        if ws is not None and not ws.closed:
            await ws.send_str(json.dumps(msg, separators=(",", ":")))

    async def _handle_ha(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        await self._send(ws, {"type": "hello", "id": self.knob_id, "fw": "virtual", "model": "virtual", "proto": 1, "paired": True})
        authed = False
        async for raw in ws:
            if raw.type != WSMsgType.TEXT:
                break
            try:
                msg = json.loads(raw.data)
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "auth":
                authed = msg.get("key") == self.key
                await self._send(ws, {"type": "auth_ok" if authed else "auth_failed"})
                if authed:
                    self._ha = ws
                    await self._send(ws, {"type": "status", "rssi": 0, "uptime": 0, "heap": 0, "page": self.page_index})
                    await self._render()
            elif authed:
                await self._handle_message(msg)
        if ws is self._ha:
            self._ha = None
            await self._render()
        return ws

    # ------------------------------------------------------------------ HA -> knob

    def _current(self) -> dict[str, Any] | None:
        if 0 <= self.page_index < len(self.pages):
            return self.pages[self.page_index]
        return None

    def _busy(self) -> bool:
        return time.monotonic() - self._last_local < ECHO_SUPPRESS or self._send_task is not None

    @staticmethod
    def _clamp(page: dict[str, Any], position: int) -> int:
        return max(page.get("min", 0), min(page.get("max", 0), position))

    async def _handle_message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "pages":
            current = self._current()
            current_id = current["id"] if current else None
            self.pages = [dict(p) for p in (msg.get("pages") or [])][:8]
            for p in self.pages:
                p["position"] = self._clamp(p, int(p.get("position", p.get("min", 0))))
            self.page_index = next((i for i, p in enumerate(self.pages) if p["id"] == current_id), 0)
            self._sent_position = None
        elif kind == "page_state":
            page = next((p for p in self.pages if p["id"] == msg.get("page")), None)
            if page is None:
                return
            local = page.get("position", 0)
            page.update({k: v for k, v in msg.items() if k not in ("type", "page", "id")})
            if page is self._current() and self._busy():
                page["position"] = local  # the user is turning: keep their value
            page["position"] = self._clamp(page, int(page.get("position", 0)))
        elif kind == "set_page":
            index = int(msg.get("index", -1))
            if 0 <= index < len(self.pages) and index != self.page_index:
                self.page_index = index
                await self._send(self._ha, {"type": "page", "index": index, "page": self.pages[index]["id"]})
        elif kind == "settings":
            self.settings.update({k: v for k, v in msg.items() if k != "type"})
        await self._render()

    # ------------------------------------------------------------------ panel -> knob

    async def rotate(self, delta: int) -> None:
        page = self._current()
        if page is None:
            return
        new = self._clamp(page, int(page.get("position", 0)) + delta)
        if new == page.get("position"):
            return
        page["position"] = new
        self._last_local = time.monotonic()
        await self._render()
        if self._send_task is None:
            self._send_task = asyncio.get_running_loop().create_task(self._send_input())

    async def _send_input(self) -> None:
        """Rate-limited: sends the latest position, at most every SEND_INTERVAL."""
        try:
            while True:
                wait = self._last_send + SEND_INTERVAL - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                page = self._current()
                if page is None or page.get("position") == self._sent_position:
                    return
                self._sent_position = page["position"]
                self._last_send = time.monotonic()
                await self._send(self._ha, {"type": "input", "page": page["id"], "position": page["position"]})
        finally:
            self._send_task = None

    async def press(self) -> None:
        page = self._current()
        if page is not None:
            self._last_local = 0
            await self._send(self._ha, {"type": "press", "page": page["id"], "position": page.get("position", 0)})

    async def next_page(self) -> None:
        if len(self.pages) > 1:
            self.page_index = (self.page_index + 1) % len(self.pages)
            self._sent_position = self.pages[self.page_index].get("position")
            await self._send(self._ha, {"type": "page", "index": self.page_index, "page": self.pages[self.page_index]["id"]})
            await self._render()

    # ------------------------------------------------------------------ panel

    def snapshot(self) -> dict[str, Any]:
        """What the display shows (same layout as DisplayTask::drawInfo)."""
        page = self._current()
        status = "" if self._ha is not None else "In attesa di HA..."
        base = {"type": "render", "status": status, "settings": self.settings, "pages": [p.get("name", "") for p in self.pages], "page_index": self.page_index}
        if page is None:
            return {**base, "title": "SmartKnob", "value": "--", "subtitle": "Nessuna pagina", "hue": 160, "min": 0, "max": -1, "position": 0, "width": 15}
        pos = int(page.get("position", 0))
        return {
            **base,
            "title": page.get("name", ""),
            "value": format_value(page, pos),
            "subtitle": page.get("subtitle", ""),
            "hue": page.get("hue", 0),
            "min": page.get("min", 0),
            "max": page.get("max", 0),
            "position": pos,
            "width": page.get("width", 10),
            "detent": float(page.get("detent", 1)) * float(self.settings.get("detent_scale", 1)),
        }

    async def _render(self) -> None:
        if not self._ui_clients:
            return
        data = json.dumps(self.snapshot())
        for ws in list(self._ui_clients):
            if not ws.closed:
                await ws.send_str(data)

    async def handle_ui(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self._ui_clients.add(ws)
        await ws.send_str(json.dumps(self.snapshot()))
        try:
            async for raw in ws:
                if raw.type != WSMsgType.TEXT:
                    break
                try:
                    msg = json.loads(raw.data)
                except ValueError:
                    continue
                action = msg.get("action")
                if action == "rotate":
                    await self.rotate(max(-50, min(50, int(msg.get("delta", 0)))))
                elif action == "press":
                    await self.press()
                elif action == "next_page":
                    await self.next_page()
        finally:
            self._ui_clients.discard(ws)
        return ws


def _virtual_knobs(hass: HomeAssistant) -> dict[str, VirtualKnob]:
    return hass.data.setdefault(DOMAIN, {}).setdefault("virtual", {})


def register_virtual(hass: HomeAssistant, knob: VirtualKnob) -> None:
    _virtual_knobs(hass)[knob.ui_token] = knob


def unregister_virtual(hass: HomeAssistant, knob: VirtualKnob) -> None:
    _virtual_knobs(hass).pop(knob.ui_token, None)


class VirtualKnobView(HomeAssistantView):
    """Panel page and its WebSocket. Shown in an admin-only sidebar iframe; the random token in the URL
    protects it (iframes can't send the Home Assistant bearer token)."""

    url = VIRTUAL_URL + "/{path:.*}"
    name = "api:smartknob:virtual"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, token: str, path: str) -> web.StreamResponse:
        knob = _virtual_knobs(self.hass).get(token)
        if knob is None:
            return web.Response(status=404)
        if path == "ws":
            return await knob.handle_ui(request)
        html = await self.hass.async_add_executor_job(PANEL_HTML.read_text, "utf-8")
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})
