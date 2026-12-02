#pragma once

#include "proto_gen/smartknob.pb.h"

// Text to show on the round display instead of the raw position number.
struct DisplayInfo {
    char title[32];     // small, top (app name)
    char value[24];     // large, center
    char subtitle[40];  // medium, below the value
    char status[32];    // small, bottom (connection problems); empty when all is fine
};

// Implemented by tasks that want to control what the display shows (e.g. Home Assistant).
class DisplayFormatter {
    public:
        virtual ~DisplayFormatter() {}
        // Returns false to fall back to the default rendering.
        virtual bool formatForDisplay(const PB_SmartKnobState& state, DisplayInfo* out) = 0;
};
