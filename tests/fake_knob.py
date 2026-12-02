"""In-process stand-in for the SmartKnob firmware WebSocket server (doc/ha_protocol.md)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from aiohttp import web


class FakeKnob:
    def __init__(self, knob_id: str = "a1b2c3", fw: str = "1.0.0") -> None:
        self.knob_id = knob_id
        self.fw = fw
        self.key: str | None = None
        self.pin: str | None = None
        self.received: list[dict[str, Any]] = []
        self._authed: web.WebSocketResponse | None = None
        self._clients: list[web.WebSocketResponse] = []
        self._runner: web.AppRunner | None = None
        self.port = 0
        self._new_message = asyncio.Condition()

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/ws", self._handle)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001

    async def stop(self) -> None:
        for ws in list(self._clients):
            await ws.close()
        if self._runner:
            await self._runner.cleanup()

    async def _send(self, ws: web.WebSocketResponse, msg: dict[str, Any]) -> None:
        await ws.send_str(json.dumps(msg))

    async def _handle(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._clients.append(ws)
        await self._send(ws, {"type": "hello", "id": self.knob_id, "fw": self.fw, "model": "view", "proto": 1, "paired": self.key is not None})
        async for raw in ws:
            msg = json.loads(raw.data)
            kind = msg.get("type")
            if kind == "pair_start":
                self.pin = "123456"
            elif kind == "pair":
                if self.pin is not None and msg.get("pin") == self.pin:
                    self.key = msg["key"]
                    self._authed = ws
                    await self._send(ws, {"type": "pair_ok"})
                else:
                    await self._send(ws, {"type": "pair_failed"})
                self.pin = None
            elif kind == "auth":
                if self.key is not None and msg.get("key") == self.key:
                    self._authed = ws
                    await self._send(ws, {"type": "auth_ok"})
                    await self._send(ws, {"type": "status", "rssi": -55, "uptime": 10, "heap": 90000, "page": 0})
                else:
                    await self._send(ws, {"type": "auth_failed"})
            elif ws is self._authed:
                async with self._new_message:
                    self.received.append(msg)
                    self._new_message.notify_all()
        self._clients.remove(ws)
        if ws is self._authed:
            self._authed = None
        return ws

    @property
    def connected(self) -> bool:
        return self._authed is not None

    async def send(self, msg: dict[str, Any]) -> None:
        assert self._authed is not None, "Home Assistant is not connected"
        await self._send(self._authed, msg)

    async def wait_for(self, kind: str, timeout: float = 5, **match: Any) -> dict[str, Any]:
        """Wait for a message of the given type (and fields) received from HA."""
        async with asyncio.timeout(timeout):
            async with self._new_message:
                while True:
                    for msg in self.received:
                        if msg.get("type") == kind and all(msg.get(k) == v for k, v in match.items()):
                            self.received.remove(msg)
                            return msg
                    await self._new_message.wait()

    async def wait_pin(self, timeout: float = 5) -> str:
        async with asyncio.timeout(timeout):
            while self.pin is None:
                await asyncio.sleep(0.01)
        return self.pin

    async def wait_connected(self, timeout: float = 5) -> None:
        async with asyncio.timeout(timeout):
            while not self.connected:
                await asyncio.sleep(0.01)
