"""Firmware updates for the knob, installed over Wi-Fi from Home Assistant."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartKnobConfigEntry
from .entity import SmartKnobEntity
from .firmware import FirmwareFile, file_md5, find_latest_firmware, firmware_url

SCAN_INTERVAL = timedelta(hours=1)


async def async_setup_entry(hass: HomeAssistant, entry: SmartKnobConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    if not entry.runtime_data.virtual:
        async_add_entities([FirmwareUpdate(entry.runtime_data)], update_before_add=True)


class FirmwareUpdate(SmartKnobEntity, UpdateEntity):
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    _attr_should_poll = True  # re-scan the firmware folders periodically
    _attr_title = "SmartKnob firmware"

    def __init__(self, knob) -> None:
        super().__init__(knob, "firmware")
        self._latest: FirmwareFile | None = None

    async def async_update(self) -> None:
        self._latest = await self.hass.async_add_executor_job(find_latest_firmware, self.hass)

    @property
    def installed_version(self) -> str | None:
        return self.knob.firmware_version

    @property
    def latest_version(self) -> str | None:
        if self._latest is None:
            return self.installed_version
        return self._latest.version

    @property
    def in_progress(self) -> bool:
        return self.knob.ota_progress is not None

    @property
    def update_percentage(self) -> int | None:
        return self.knob.ota_progress

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        await self.async_update()
        if self._latest is None:
            raise HomeAssistantError("No firmware file found (custom_components/smartknob/firmware or config/smartknob_firmware)")
        if version is not None and version != self._latest.version:
            raise HomeAssistantError(f"Firmware {version} not available, only {self._latest.version}")
        try:
            url = firmware_url(self.hass, self._latest.path)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        size, md5 = await self.hass.async_add_executor_job(file_md5, self._latest.path)
        await self.knob.async_start_ota(url, size, md5)
