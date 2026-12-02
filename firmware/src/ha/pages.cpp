#if SK_HA

#include "pages.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

namespace sk {

namespace {

void copyStr(char* dst, size_t n, const char* src) {
    if (src == nullptr) src = "";
    strncpy(dst, src, n - 1);
    dst[n - 1] = '\0';
}

float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

}  // namespace

bool parsePage(JsonObjectConst obj, Page& page, bool partial) {
    if (obj.isNull()) return false;
    if (!partial) {
        const char* id = obj["id"];
        if (id == nullptr || id[0] == '\0') return false;
        page = Page();
        copyStr(page.id, sizeof(page.id), id);
    }

    if (obj.containsKey("name")) copyStr(page.name, sizeof(page.name), obj["name"]);
    if (obj.containsKey("hue")) page.hue = (uint8_t)(obj["hue"].as<int>() & 0xFF);
    if (obj.containsKey("min")) page.min_position = obj["min"];
    if (obj.containsKey("max")) page.max_position = obj["max"];
    // Haptic values are clamped to ranges the motor task accepts as stable
    if (obj.containsKey("width")) page.width_degrees = clampf(obj["width"], 0.5f, 180);
    if (obj.containsKey("detent")) page.detent_strength = clampf(obj["detent"], 0, 5);
    if (obj.containsKey("endstop")) page.endstop_strength = clampf(obj["endstop"], 0, 5);
    if (obj.containsKey("snap")) page.snap_point = clampf(obj["snap"], 0.5f, 2);
    if (obj.containsKey("subtitle")) copyStr(page.subtitle, sizeof(page.subtitle), obj["subtitle"]);
    if (obj.containsKey("position") && !obj["position"].isNull()) {
        page.position = obj["position"];
        page.has_position = true;
    }

    JsonObjectConst fmt = obj["fmt"];
    if (!fmt.isNull()) {
        if (fmt.containsKey("scale")) page.fmt.scale = fmt["scale"];
        if (fmt.containsKey("offset")) page.fmt.offset = fmt["offset"];
        if (fmt.containsKey("dec")) page.fmt.decimals = (uint8_t)clampf(fmt["dec"], 0, 3);
        if (fmt.containsKey("suffix")) copyStr(page.fmt.suffix, sizeof(page.fmt.suffix), fmt["suffix"]);
        if (fmt.containsKey("zero")) copyStr(page.fmt.zero, sizeof(page.fmt.zero), fmt["zero"]);
        if (fmt.containsKey("labels")) {
            page.fmt.label_count = 0;
            for (JsonVariantConst l : fmt["labels"].as<JsonArrayConst>()) {
                if (page.fmt.label_count >= MAX_LABELS) break;
                copyStr(page.fmt.labels[page.fmt.label_count], sizeof(page.fmt.labels[0]), l.as<const char*>());
                page.fmt.label_count++;
            }
        }
    }

    if (page.max_position < page.min_position) page.max_position = page.min_position;
    return true;
}

int parsePages(JsonVariantConst pages, Page* out, uint8_t max_pages) {
    JsonArrayConst arr = pages.is<JsonArrayConst>() ? pages.as<JsonArrayConst>() : pages["pages"].as<JsonArrayConst>();
    if (arr.isNull()) return -1;
    int count = 0;
    for (JsonVariantConst p : arr) {
        if (count >= max_pages) break;
        if (parsePage(p.as<JsonObjectConst>(), out[count], false)) count++;
    }
    return count;
}

int32_t clampPosition(const Page& page, int32_t position) {
    if (position < page.min_position) return page.min_position;
    if (position > page.max_position) return page.max_position;
    return position;
}

void formatValue(const Page& page, int32_t position, char* out, size_t n) {
    const ValueFormat& f = page.fmt;
    if (f.label_count > 0) {
        int32_t i = position - page.min_position;
        if (i < 0) i = 0;
        if (i >= f.label_count) i = f.label_count - 1;
        copyStr(out, n, f.labels[i]);
        return;
    }
    float value = position * f.scale + f.offset;
    if (f.zero[0] != '\0' && fabsf(value) < 1e-6f) {
        copyStr(out, n, f.zero);
        return;
    }
    snprintf(out, n, "%.*f%s", f.decimals, value, f.suffix);
}

}  // namespace sk

#endif  // SK_HA
