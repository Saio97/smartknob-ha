# SmartKnob + Home Assistant

Firmware and Home Assistant integration for the [SmartKnob View](https://github.com/scottbez1/smartknob)
by Scott Bezek: a haptic knob with programmable detents and a round display.

- `firmware/`: the original SmartKnob firmware (from scottbez1/smartknob, Apache 2.0) plus a Wi-Fi link to
  Home Assistant (`firmware/src/ha/`). PlatformIO environment `view_ha`.
- `custom_components/smartknob/`: Home Assistant integration (install with HACS as a custom repository).
  Discovers knobs over mDNS, pairs with a PIN shown on the display, lets you choose the pages
  (light, switch, volume, thermostat, blinds, fan, number, scenes) from the UI, exposes settings,
  press events and firmware updates.
  A virtual knob with a sidebar panel lets you set up pages before you have the hardware.

Documentation (Italian): [doc/home_assistant_it.md](doc/home_assistant_it.md).
Protocol between knob and Home Assistant: [doc/ha_protocol.md](doc/ha_protocol.md).

Tests: `pip install pytest-homeassistant-custom-component && pytest`.

Based on commit 4eb9883 of scottbez1/smartknob. Licensed under the Apache License 2.0 (see LICENSE.txt).
