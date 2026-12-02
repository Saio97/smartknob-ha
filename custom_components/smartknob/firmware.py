"""Firmware files and the HTTP endpoint the knob downloads them from."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import secrets
import time

from aiohttp import web
from awesomeversion import AwesomeVersion, AwesomeVersionException

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DOMAIN, FIRMWARE_URL_PATH

FIRMWARE_RE = re.compile(r"^smartknob-(?P<model>[a-z0-9]+)-(?P<version>\d+\.\d+\.\d+)\.bin$")
TOKEN_TTL = 600
BUNDLED_DIR = Path(__file__).parent / "firmware"
USER_DIR_NAME = "smartknob_firmware"


@dataclass
class FirmwareFile:
    version: str
    path: Path
    bundled: bool


def _scan(directory: Path, model: str, bundled: bool) -> list[FirmwareFile]:
    if not directory.is_dir():
        return []
    found = []
    for f in directory.iterdir():
        m = FIRMWARE_RE.match(f.name)
        if m and m.group("model") == model:
            found.append(FirmwareFile(m.group("version"), f, bundled))
    return found


def find_latest_firmware(hass: HomeAssistant, model: str = "view") -> FirmwareFile | None:
    """Newest firmware, bundled with the integration or put in <config>/smartknob_firmware/.

    Runs in the executor (file system access).
    """
    files = _scan(BUNDLED_DIR, model, True) + _scan(Path(hass.config.path(USER_DIR_NAME)), model, False)
    best: FirmwareFile | None = None
    for f in files:
        try:
            if best is None or AwesomeVersion(f.version) > AwesomeVersion(best.version):
                best = f
        except AwesomeVersionException:
            continue
    return best


def file_md5(path: Path) -> tuple[int, str]:
    data = path.read_bytes()
    return len(data), hashlib.md5(data).hexdigest()  # noqa: S324 - integrity check required by the ESP32 updater


def _tokens(hass: HomeAssistant) -> dict[str, tuple[Path, float]]:
    return hass.data.setdefault(DOMAIN, {}).setdefault("fw_tokens", {})


def firmware_url(hass: HomeAssistant, path: Path) -> str:
    """One-time URL (valid TOKEN_TTL seconds) the knob can download the file from."""
    tokens = _tokens(hass)
    now = time.monotonic()
    for token, (_, expiry) in list(tokens.items()):
        if expiry < now:
            del tokens[token]
    token = secrets.token_urlsafe(24)
    tokens[token] = (path, now + TOKEN_TTL)
    try:
        base = get_url(hass, allow_external=False, allow_cloud=False, prefer_external=False)
    except NoURLAvailableError as err:
        raise ValueError("Set the local network URL of Home Assistant in Settings > System > Network") from err
    if base.startswith("https://"):
        raise ValueError("The knob can only download over http: set a local http URL in Settings > System > Network")
    return base.rstrip("/") + FIRMWARE_URL_PATH.format(token=token)


class FirmwareView(HomeAssistantView):
    """Serves firmware files to knobs. No auth: protected by a random short-lived token."""

    url = FIRMWARE_URL_PATH
    name = "api:smartknob:firmware"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, token: str) -> web.StreamResponse:
        entry = _tokens(self.hass).get(token)
        if entry is None or entry[1] < time.monotonic():
            return web.Response(status=404)
        return web.FileResponse(entry[0], headers={"Content-Type": "application/octet-stream"})
