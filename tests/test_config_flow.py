"""Config flow: manual add, PIN pairing, discovery, reauth."""

from __future__ import annotations

from ipaddress import ip_address
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.smartknob.const import DOMAIN


async def test_user_pairing(hass: HomeAssistant, fake_knob) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "manual"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "manual"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "127.0.0.1", "port": fake_knob.port})
    assert result["step_id"] == "pair"
    assert await fake_knob.wait_pin() == "123456"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"pin": "000000"})
    assert result["errors"] == {"base": "invalid_pin"}
    assert await fake_knob.wait_pin() == "123456"  # a new PIN was requested

    with patch("custom_components.smartknob.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"pin": "123456"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["knob_id"] == "a1b2c3"
    assert result["data"]["key"] == fake_knob.key
    assert result["options"] == {"pages": []}


async def test_user_cannot_connect(hass: HomeAssistant, socket_enabled) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "manual"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "127.0.0.1", "port": 1})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_zeroconf(hass: HomeAssistant, fake_knob) -> None:
    info = ZeroconfServiceInfo(
        ip_address=ip_address("127.0.0.1"),
        ip_addresses=[ip_address("127.0.0.1")],
        hostname="smartknob-a1b2c3.local.",
        name="smartknob-a1b2c3._smartknob._tcp.local.",
        port=fake_knob.port,
        type="_smartknob._tcp.local.",
        properties={"id": "a1b2c3", "fw": "0.1.0"},
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info)
    assert result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "pair"
    await fake_knob.wait_pin()
    with patch("custom_components.smartknob.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"pin": "123456"})
    assert result["type"] is FlowResultType.CREATE_ENTRY

    # Same knob again at a new address: just updates the host
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
