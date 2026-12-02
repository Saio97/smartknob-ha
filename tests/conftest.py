"""Fixtures for SmartKnob integration tests."""

from __future__ import annotations

import pytest

from .fake_knob import FakeKnob

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
async def fake_knob(socket_enabled):
    knob = FakeKnob()
    await knob.start()
    yield knob
    await knob.stop()
