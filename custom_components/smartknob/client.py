"""WebSocket client for the SmartKnob firmware (see doc/ha_protocol.md)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import json
import logging
from typing import Any

import aiohttp

from .const import WS_PATH

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 10
RECONNECT_MIN = 2
RECONNECT_MAX = 60


class SmartKnobError(Exception):
    """Generic SmartKnob error."""


class CannotConnect(SmartKnobError):
    """The knob could not be reached."""


class InvalidAuth(SmartKnobError):
    """The knob rejected the key or PIN."""


def ws_url(host: str, port: int) -> str:
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"  # IPv6
    return f"ws://{host}:{port}{WS_PATH}"


class KnobConnection:
    """A single WebSocket connection, used by the config flow for pairing."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int) -> None:
        self._session = session
        self._url = ws_url(host, port)
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self.hello: dict[str, Any] = {}

    async def connect(self) -> dict[str, Any]:
        """Connect and return the knob's hello message."""
        try:
            self._ws = await self._session.ws_connect(self._url, timeout=aiohttp.ClientWSTimeout(ws_close=CONNECT_TIMEOUT), heartbeat=30)
            self.hello = await self.receive("hello")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            await self.close()
            raise CannotConnect(str(err)) from err
        return self.hello

    async def send(self, msg: dict[str, Any]) -> None:
        if self._ws is None or self._ws.closed:
            raise CannotConnect("not connected")
        await self._ws.send_str(json.dumps(msg, separators=(",", ":")))

    async def receive(self, *types: str, timeout: float = CONNECT_TIMEOUT) -> dict[str, Any]:
        """Wait for the next message of one of the given types."""
        assert self._ws is not None
        async with asyncio.timeout(timeout):
            while True:
                msg = await self._ws.receive()
                if msg.type != aiohttp.WSMsgType.TEXT:
                    raise CannotConnect(f"connection closed ({msg.type})")
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if not types or data.get("type") in types:
                    return data

    async def pair_start(self) -> None:
        await self.send({"type": "pair_start"})

    async def pair(self, pin: str, key: str) -> None:
        await self.send({"type": "pair", "pin": pin.strip(), "key": key})
        try:
            result = await self.receive("pair_ok", "pair_failed")
        except (asyncio.TimeoutError, aiohttp.ClientError) as err:
            raise CannotConnect(str(err)) from err
        if result["type"] != "pair_ok":
            raise InvalidAuth

    async def authenticate(self, key: str) -> None:
        await self.send({"type": "auth", "key": key})
        try:
            result = await self.receive("auth_ok", "auth_failed")
        except (asyncio.TimeoutError, aiohttp.ClientError) as err:
            raise CannotConnect(str(err)) from err
        if result["type"] != "auth_ok":
            raise InvalidAuth

    async def iter_messages(self):
        assert self._ws is not None
        async for msg in self._ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                break
            try:
                yield json.loads(msg.data)
            except ValueError:
                _LOGGER.debug("Ignoring invalid message: %s", msg.data)

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None


class KnobClient:
    """Keeps an authenticated connection to a paired knob, reconnecting as needed."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        key: str,
        on_message: Callable[[dict[str, Any]], Awaitable[None]],
        on_connection_change: Callable[[bool, dict[str, Any]], Awaitable[None]],
    ) -> None:
        self._session = session
        self.host = host
        self.port = port
        self._key = key
        self._on_message = on_message
        self._on_connection_change = on_connection_change
        self._conn: KnobConnection | None = None
        self._task: asyncio.Task | None = None
        self._stop = False
        self._reconnect_now = asyncio.Event()
        self.auth_failed = False

    @property
    def connected(self) -> bool:
        return self._conn is not None and self._conn.connected

    def start(self, create_task: Callable[..., asyncio.Task]) -> None:
        self._task = create_task(self._run())

    def update_host(self, host: str, port: int) -> None:
        """Called when zeroconf sees the knob at a new address."""
        if (host, port) != (self.host, self.port):
            self.host, self.port = host, port
        self._reconnect_now.set()

    async def stop(self) -> None:
        self._stop = True
        if self._conn is not None:
            await self._conn.close()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def send(self, msg: dict[str, Any]) -> bool:
        if not self.connected:
            return False
        try:
            await self._conn.send(msg)  # type: ignore[union-attr]
        except (CannotConnect, aiohttp.ClientError, ConnectionResetError) as err:
            _LOGGER.debug("Send to %s failed: %s", self.host, err)
            return False
        return True

    async def _run(self) -> None:
        delay = RECONNECT_MIN
        while not self._stop:
            conn = KnobConnection(self._session, self.host, self.port)
            try:
                hello = await conn.connect()
                await conn.authenticate(self._key)
            except InvalidAuth:
                _LOGGER.error("SmartKnob at %s rejected the pairing key: remove and add it again", self.host)
                self.auth_failed = True
                await conn.close()
                await self._on_connection_change(False, {})
                return
            except (CannotConnect, asyncio.TimeoutError) as err:
                _LOGGER.debug("Cannot connect to SmartKnob at %s: %s", self.host, err)
                await conn.close()
                await self._wait(delay)
                delay = min(delay * 2, RECONNECT_MAX)
                continue

            _LOGGER.info("Connected to SmartKnob %s at %s", hello.get("id"), self.host)
            self._conn = conn
            delay = RECONNECT_MIN
            await self._on_connection_change(True, hello)
            try:
                async for msg in conn.iter_messages():
                    try:
                        await self._on_message(msg)
                    except Exception:  # noqa: BLE001 - keep the connection alive
                        _LOGGER.exception("Error handling SmartKnob message %s", msg)
            except (aiohttp.ClientError, ConnectionResetError) as err:
                _LOGGER.debug("SmartKnob connection error: %s", err)
            finally:
                self._conn = None
                await conn.close()
            if self._stop:
                return
            _LOGGER.info("Disconnected from SmartKnob at %s", self.host)
            await self._on_connection_change(False, {})
            await self._wait(RECONNECT_MIN)

    async def _wait(self, seconds: float) -> None:
        self._reconnect_now.clear()
        try:
            async with asyncio.timeout(seconds):
                await self._reconnect_now.wait()
        except asyncio.TimeoutError:
            pass
