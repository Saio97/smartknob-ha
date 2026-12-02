#pragma once

// Pages received from the Home Assistant integration (see doc/ha_protocol.md).
// Free of Arduino dependencies (only ArduinoJson) so it can be tested on a PC.

#include <stddef.h>
#include <stdint.h>

#include <ArduinoJson.h>

namespace sk {

static const uint8_t MAX_PAGES = 8;
static const uint8_t MAX_LABELS = 8;

struct ValueFormat {
    float scale = 1;
    float offset = 0;
    uint8_t decimals = 0;
    char suffix[8] = "";
    char zero[12] = "";  // shown instead of the number when the value is 0 (e.g. "OFF")
    char labels[MAX_LABELS][16] = {};
    uint8_t label_count = 0;
};

struct Page {
    char id[16] = "";
    char name[32] = "";
    uint8_t hue = 0;
    int32_t min_position = 0;
    int32_t max_position = 10;
    float width_degrees = 10;
    float detent_strength = 1;
    float endstop_strength = 1;
    float snap_point = 1.1f;
    ValueFormat fmt;
    int32_t position = 0;
    bool has_position = false;
    char subtitle[40] = "";
};

// Fills `page` from JSON. With partial=true only the fields present are changed (page_state).
// Returns false if the JSON is not a valid page.
bool parsePage(JsonObjectConst obj, Page& page, bool partial);

// Parses {"pages":[...]} or a bare array. Returns the number of pages, or -1 on error.
int parsePages(JsonVariantConst pages, Page* out, uint8_t max_pages);

// Text shown in the middle of the display for a knob position.
void formatValue(const Page& page, int32_t position, char* out, size_t n);

// Clamps a position to the page bounds.
int32_t clampPosition(const Page& page, int32_t position);

}  // namespace sk
