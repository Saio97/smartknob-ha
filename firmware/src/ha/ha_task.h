#pragma once

#if SK_HA

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <WebSocketsServer.h>

#include "../display_formatter.h"
#include "../logger.h"
#include "../motor_task.h"
#include "../task.h"
#include "pages.h"

// Wi-Fi link to the SmartKnob Home Assistant integration (custom_components/smartknob).
//
// The knob runs a small WebSocket server and announces itself over mDNS; Home Assistant discovers
// it, pairs with a PIN shown on the display and then sends the pages to show. The knob reports
// rotation and presses back, and HA turns them into service calls. See doc/ha_protocol.md.
class HaTask : public Task<HaTask>, public DisplayFormatter {
    friend class Task<HaTask>;

    public:
        HaTask(const uint8_t task_core, MotorTask& motor_task);
        ~HaTask();

        QueueHandle_t getKnobStateQueue() { return knob_state_queue_; }
        void setLogger(Logger* logger) { logger_ = logger; }

        // Thread-safe, called from the interface task.
        void shortPress();
        void nextApp();
        void resetPairing();

        // Settings from Home Assistant, read by the interface task (0-255).
        uint8_t ledBrightness() const { return led_brightness_; }
        uint8_t displayBrightness() const { return display_brightness_; }
        bool autoBrightness() const { return auto_brightness_; }

        bool formatForDisplay(const PB_SmartKnobState& state, DisplayInfo* out) override;

    protected:
        void run();

    private:
        enum class Action : uint8_t { SHORT_PRESS, NEXT_PAGE, RESET_PAIRING };

        MotorTask& motor_task_;
        Logger* logger_ = nullptr;
        QueueHandle_t knob_state_queue_;
        QueueHandle_t action_queue_;
        SemaphoreHandle_t mutex_;

        WebSocketsServer ws_;
        Preferences prefs_;
        DynamicJsonDocument rx_doc_;
        DynamicJsonDocument tx_doc_;
        char tx_buf_[512];
        char log_buf_[128];
        char device_id_[8];

        // --- protected by mutex_ (read by the display task) ---
        sk::Page* pages_;  // MAX_PAGES
        uint8_t page_count_ = 0;
        uint8_t page_index_ = 0;
        bool wifi_connected_ = false;
        int8_t client_ = -1;      // authenticated HA connection, -1 if none
        uint32_t pin_ = 0;        // pairing PIN on screen, 0 if not pairing
        int8_t ota_percent_ = -1; // firmware update in progress
        // ---

        volatile uint8_t led_brightness_ = 255;
        volatile uint8_t display_brightness_ = 255;
        volatile bool auto_brightness_ = true;
        float detent_scale_ = 1;

        char key_[65] = "";       // shared secret set at pairing
        int8_t pin_client_ = -1;
        uint32_t pin_started_ms_ = 0;

        PB_SmartKnobConfig config_ = {};
        uint8_t nonce_ = 100;
        int32_t knob_position_ = 0;
        int32_t sent_position_ = 0;
        bool pending_send_ = false;
        uint32_t last_local_change_ms_ = 0;
        uint32_t last_send_ms_ = 0;
        uint32_t last_status_ms_ = 0;

        char ota_url_[200] = "";
        char ota_md5_[33] = "";

        void loadStored();
        void savePages(JsonVariantConst pages);
        void saveSettings();
        void applySettings(JsonObjectConst s);

        void applyPage();
        void setKnobPosition(int32_t position);

        void onWsEvent(uint8_t num, WStype_t type, uint8_t* payload, size_t length);
        void handleMessage(uint8_t num, uint8_t* payload, size_t length);
        void sendHello(uint8_t num);
        void sendStatus();
        void sendDoc(int8_t num);
        bool currentPageId(char* out, size_t n);

        void handleKnobState(const PB_SmartKnobState& state);
        void handleAction(Action action);
        void runOta();

        void log(const char* msg);
};

#endif
