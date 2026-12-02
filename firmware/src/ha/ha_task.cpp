#if SK_HA

#include "ha_task.h"

#include <ArduinoOTA.h>
#include <ESPmDNS.h>
#include <HTTPClient.h>
#include <Update.h>
#include <WiFi.h>

#include "../semaphore_guard.h"

// ---- User configuration (Wi-Fi) ----
#if defined(SK_USER_CONFIG)
    #include SK_USER_CONFIG
#elif __has_include("user_config.h")
    #include "user_config.h"
#else
    #warning "firmware/src/ha/user_config.h not found: using user_config.example.h. Copy it and fill in your Wi-Fi."
    #include "user_config.example.h"
#endif

#ifndef SK_FW_VERSION
    #define SK_FW_VERSION "0.1.0"
#endif
#define SK_PROTO_VERSION 1

static const uint32_t SEND_INTERVAL_MS = 250;     // max rate of "input" messages while turning
static const uint32_t ECHO_SUPPRESS_MS = 1500;    // ignore HA position updates while the user turns
static const uint32_t STATUS_INTERVAL_MS = 60000;
static const uint32_t PIN_TIMEOUT_MS = 120000;

HaTask::HaTask(const uint8_t task_core, MotorTask& motor_task)
    : Task("HomeAssistant", 8192, 1, task_core),
      motor_task_(motor_task),
      ws_(80, "", ""),
      rx_doc_(8192),
      tx_doc_(1024) {
    knob_state_queue_ = xQueueCreate(1, sizeof(PB_SmartKnobState));
    assert(knob_state_queue_ != NULL);
    action_queue_ = xQueueCreate(5, sizeof(Action));
    assert(action_queue_ != NULL);
    mutex_ = xSemaphoreCreateMutex();
    assert(mutex_ != NULL);
    pages_ = new sk::Page[sk::MAX_PAGES];
}

HaTask::~HaTask() {
    delete[] pages_;
    vQueueDelete(knob_state_queue_);
    vQueueDelete(action_queue_);
    vSemaphoreDelete(mutex_);
}

void HaTask::shortPress() {
    Action a = Action::SHORT_PRESS;
    xQueueSend(action_queue_, &a, 0);
}

void HaTask::nextApp() {
    Action a = Action::NEXT_PAGE;
    xQueueSend(action_queue_, &a, 0);
}

void HaTask::resetPairing() {
    Action a = Action::RESET_PAIRING;
    xQueueSend(action_queue_, &a, 0);
}

void HaTask::log(const char* msg) {
    if (logger_ != nullptr) {
        logger_->log(msg);
    }
}

// ------------------------------------------------------------------------------------------
// Storage (NVS)
// ------------------------------------------------------------------------------------------

void HaTask::loadStored() {
    prefs_.begin("smartknob", false);
    String key = prefs_.getString("key", "");
    strlcpy(key_, key.c_str(), sizeof(key_));

    led_brightness_ = prefs_.getUChar("led", 255);
    display_brightness_ = prefs_.getUChar("disp", 255);
    auto_brightness_ = prefs_.getBool("auto", true);
    detent_scale_ = prefs_.getFloat("detent", 1);

    String pages = prefs_.getString("pages", "");
    if (pages.length() > 0 && deserializeJson(rx_doc_, pages) == DeserializationError::Ok) {
        SemaphoreGuard lock(mutex_);
        int n = sk::parsePages(rx_doc_.as<JsonVariantConst>(), pages_, sk::MAX_PAGES);
        page_count_ = n > 0 ? n : 0;
        page_index_ = 0;
    }
    snprintf(log_buf_, sizeof(log_buf_), "HA: %d stored pages, %s", page_count_, key_[0] ? "paired" : "not paired");
    log(log_buf_);
}

void HaTask::savePages(JsonVariantConst pages) {
    String s;
    serializeJson(pages, s);
    if (s.length() < 3900) {  // NVS string limit is ~4000 bytes
        prefs_.putString("pages", s);
    } else {
        log("HA: pages too large to store, they will be resent by HA after reboot");
        prefs_.remove("pages");
    }
}

void HaTask::saveSettings() {
    prefs_.putUChar("led", led_brightness_);
    prefs_.putUChar("disp", display_brightness_);
    prefs_.putBool("auto", auto_brightness_);
    prefs_.putFloat("detent", detent_scale_);
}

void HaTask::applySettings(JsonObjectConst s) {
    if (s.containsKey("led_brightness")) led_brightness_ = constrain(s["led_brightness"].as<int>(), 0, 255);
    if (s.containsKey("display_brightness")) display_brightness_ = constrain(s["display_brightness"].as<int>(), 0, 255);
    if (s.containsKey("auto_brightness")) auto_brightness_ = s["auto_brightness"];
    if (s.containsKey("detent_scale")) {
        float d = constrain(s["detent_scale"].as<float>(), 0.0f, 2.0f);
        if (d != detent_scale_) {
            detent_scale_ = d;
            if (page_count_ > 0) {
                config_.detent_strength_unit = pages_[page_index_].detent_strength * detent_scale_;
                motor_task_.setConfig(config_);  // same nonce: position unchanged
            }
        }
    }
    saveSettings();
}

// ------------------------------------------------------------------------------------------
// Main loop
// ------------------------------------------------------------------------------------------

void HaTask::run() {
    uint8_t mac[6];
    WiFi.macAddress(mac);
    snprintf(device_id_, sizeof(device_id_), "%02x%02x%02x", mac[3], mac[4], mac[5]);

    loadStored();
    applyPage();

    // Give the display task time to allocate its framebuffer before Wi-Fi fragments the heap.
    delay(1500);

    #ifdef SK_HOSTNAME
        String hostname = SK_HOSTNAME;
    #else
        String hostname = String("smartknob-") + device_id_;
    #endif

    snprintf(log_buf_, sizeof(log_buf_), "HA: connecting to Wi-Fi '%s' as %s", SK_WIFI_SSID, hostname.c_str());
    log(log_buf_);
    WiFi.mode(WIFI_STA);
    WiFi.config(INADDR_NONE, INADDR_NONE, INADDR_NONE);  // needed for setHostname on arduino-esp32 1.0.x
    WiFi.setHostname(hostname.c_str());
    WiFi.setSleep(false);  // lower latency; the knob is USB powered anyway
    WiFi.setAutoReconnect(true);
    WiFi.begin(SK_WIFI_SSID, SK_WIFI_PASSWORD);

    ws_.onEvent([this](uint8_t num, WStype_t type, uint8_t* payload, size_t length) {
        onWsEvent(num, type, payload, length);
    });
    ws_.enableHeartbeat(15000, 5000, 2);

    bool network_started = false;

    while (1) {
        PB_SmartKnobState knob_state;
        if (xQueueReceive(knob_state_queue_, &knob_state, 0) == pdTRUE) {
            handleKnobState(knob_state);
        }

        Action action;
        while (xQueueReceive(action_queue_, &action, 0) == pdTRUE) {
            handleAction(action);
        }

        bool wifi = WiFi.status() == WL_CONNECTED;
        if (wifi != wifi_connected_) {
            {
                SemaphoreGuard lock(mutex_);
                wifi_connected_ = wifi;
            }
            if (wifi) {
                snprintf(log_buf_, sizeof(log_buf_), "HA: Wi-Fi connected, IP %s", WiFi.localIP().toString().c_str());
                log(log_buf_);
            } else {
                log("HA: Wi-Fi disconnected");
            }
        }

        if (wifi && !network_started) {
            #ifdef SK_OTA_PASSWORD
                ArduinoOTA.setHostname(hostname.c_str());
                ArduinoOTA.setPassword(SK_OTA_PASSWORD);
                ArduinoOTA.begin();  // also starts mDNS
            #else
                MDNS.begin(hostname.c_str());
            #endif
            ws_.begin();
            MDNS.addService("smartknob", "tcp", 80);
            MDNS.addServiceTxt("smartknob", "tcp", "id", String(device_id_));
            MDNS.addServiceTxt("smartknob", "tcp", "fw", String(SK_FW_VERSION));
            MDNS.addServiceTxt("smartknob", "tcp", "model", String("view"));
            MDNS.addServiceTxt("smartknob", "tcp", "proto", String(SK_PROTO_VERSION));
            network_started = true;
            log("HA: waiting for Home Assistant on port 80");
        }

        if (network_started) {
            ws_.loop();
            #ifdef SK_OTA_PASSWORD
                ArduinoOTA.handle();
            #endif
        }

        if (ota_url_[0] != '\0') {
            runOta();
        }

        uint32_t now = millis();

        if (pin_ != 0 && now - pin_started_ms_ > PIN_TIMEOUT_MS) {
            SemaphoreGuard lock(mutex_);
            pin_ = 0;
            pin_client_ = -1;
        }

        // Rate-limited sending of the knob position
        if (pending_send_ && client_ >= 0 && now - last_send_ms_ >= SEND_INTERVAL_MS) {
            char id[16];
            if (currentPageId(id, sizeof(id))) {
                tx_doc_.clear();
                tx_doc_["type"] = "input";
                tx_doc_["page"] = id;
                tx_doc_["position"] = knob_position_;
                sendDoc(client_);
            }
            sent_position_ = knob_position_;
            pending_send_ = false;
            last_send_ms_ = now;
        }

        if (client_ >= 0 && now - last_status_ms_ > STATUS_INTERVAL_MS) {
            sendStatus();
        }

        delay(2);
    }
}

// ------------------------------------------------------------------------------------------
// Pages / knob
// ------------------------------------------------------------------------------------------

bool HaTask::currentPageId(char* out, size_t n) {
    if (page_count_ == 0) return false;
    strlcpy(out, pages_[page_index_].id, n);
    return true;
}

void HaTask::applyPage() {
    config_ = {};
    int32_t position = 0;
    if (page_count_ == 0) {
        // No pages yet: a plain knob with soft detents
        config_.min_position = 0;
        config_.max_position = -1;
        config_.position_width_radians = 15 * PI / 180;
        config_.detent_strength_unit = 0.5;
        config_.endstop_strength_unit = 1;
        config_.snap_point = 1.1;
        strlcpy(config_.text, "SmartKnob", sizeof(config_.text));
        config_.led_hue = 160;
    } else {
        const sk::Page& p = pages_[page_index_];
        position = sk::clampPosition(p, p.has_position ? p.position : p.min_position);
        config_.min_position = p.min_position;
        config_.max_position = p.max_position;
        config_.position_width_radians = p.width_degrees * PI / 180;
        config_.detent_strength_unit = p.detent_strength * detent_scale_;
        config_.endstop_strength_unit = p.endstop_strength;
        config_.snap_point = p.snap_point;
        strlcpy(config_.text, p.name, sizeof(config_.text));
        config_.led_hue = p.hue;
    }
    config_.position = position;
    config_.position_nonce = ++nonce_;

    knob_position_ = position;
    sent_position_ = position;
    pending_send_ = false;
    motor_task_.setConfig(config_);
}

void HaTask::setKnobPosition(int32_t position) {
    config_.position = position;
    config_.sub_position_unit = 0;
    config_.position_nonce = ++nonce_;
    knob_position_ = position;
    sent_position_ = position;
    motor_task_.setConfig(config_);
}

void HaTask::handleKnobState(const PB_SmartKnobState& state) {
    // Ignore states published before the motor applied our latest config.
    if (state.config.position_nonce != nonce_) {
        return;
    }
    if (state.current_position != knob_position_) {
        knob_position_ = state.current_position;
        last_local_change_ms_ = millis();
        if (page_count_ > 0) {
            SemaphoreGuard lock(mutex_);
            pages_[page_index_].position = knob_position_;
            pages_[page_index_].has_position = true;
            pending_send_ = knob_position_ != sent_position_;
        }
    }
}

void HaTask::handleAction(Action action) {
    switch (action) {
        case Action::NEXT_PAGE: {
            if (page_count_ <= 1) break;
            {
                SemaphoreGuard lock(mutex_);
                page_index_ = (page_index_ + 1) % page_count_;
            }
            applyPage();
            if (client_ >= 0) {
                tx_doc_.clear();
                tx_doc_["type"] = "page";
                tx_doc_["index"] = page_index_;
                tx_doc_["page"] = pages_[page_index_].id;
                sendDoc(client_);
            }
            break;
        }
        case Action::SHORT_PRESS: {
            char id[16];
            if (client_ < 0 || !currentPageId(id, sizeof(id))) {
                log("HA: press ignored, Home Assistant not connected");
                break;
            }
            tx_doc_.clear();
            tx_doc_["type"] = "press";
            tx_doc_["page"] = id;
            tx_doc_["position"] = knob_position_;
            sendDoc(client_);
            // Let the resulting state change move the knob right away
            last_local_change_ms_ = 0;
            break;
        }
        case Action::RESET_PAIRING: {
            log("HA: pairing reset");
            key_[0] = '\0';
            prefs_.remove("key");
            if (client_ >= 0) ws_.disconnect(client_);
            SemaphoreGuard lock(mutex_);
            client_ = -1;
            break;
        }
    }
}

// ------------------------------------------------------------------------------------------
// WebSocket server
// ------------------------------------------------------------------------------------------

void HaTask::sendDoc(int8_t num) {
    if (num < 0) return;
    size_t n = serializeJson(tx_doc_, tx_buf_, sizeof(tx_buf_));
    if (n == 0 || n >= sizeof(tx_buf_) - 1) {
        log("HA: message too long, not sent");
        return;
    }
    ws_.sendTXT(num, tx_buf_, n);
}

void HaTask::sendHello(uint8_t num) {
    tx_doc_.clear();
    tx_doc_["type"] = "hello";
    tx_doc_["id"] = device_id_;
    tx_doc_["fw"] = SK_FW_VERSION;
    tx_doc_["model"] = "view";
    tx_doc_["proto"] = SK_PROTO_VERSION;
    tx_doc_["paired"] = key_[0] != '\0';
    sendDoc(num);
}

void HaTask::sendStatus() {
    last_status_ms_ = millis();
    tx_doc_.clear();
    tx_doc_["type"] = "status";
    tx_doc_["rssi"] = WiFi.RSSI();
    tx_doc_["uptime"] = millis() / 1000;
    tx_doc_["heap"] = ESP.getFreeHeap();
    tx_doc_["page"] = page_index_;
    sendDoc(client_);
}

void HaTask::onWsEvent(uint8_t num, WStype_t type, uint8_t* payload, size_t length) {
    switch (type) {
        case WStype_CONNECTED:
            snprintf(log_buf_, sizeof(log_buf_), "HA: client %d connected from %s", num, ws_.remoteIP(num).toString().c_str());
            log(log_buf_);
            sendHello(num);
            break;
        case WStype_DISCONNECTED:
            if (num == client_) {
                log("HA: Home Assistant disconnected");
                SemaphoreGuard lock(mutex_);
                client_ = -1;
            }
            if (num == pin_client_) {
                SemaphoreGuard lock(mutex_);
                pin_ = 0;
                pin_client_ = -1;
            }
            break;
        case WStype_TEXT:
            handleMessage(num, payload, length);
            break;
        default:
            break;
    }
}

void HaTask::handleMessage(uint8_t num, uint8_t* payload, size_t length) {
    DeserializationError err = deserializeJson(rx_doc_, (const char*)payload, length);
    if (err) {
        snprintf(log_buf_, sizeof(log_buf_), "HA: JSON error %s (%u bytes)", err.c_str(), (unsigned)length);
        log(log_buf_);
        return;
    }
    const char* type = rx_doc_["type"] | "";

    // ---- Unauthenticated messages ----
    if (strcmp(type, "auth") == 0) {
        const char* key = rx_doc_["key"] | "";
        tx_doc_.clear();
        if (key_[0] != '\0' && strcmp(key, key_) == 0) {
            {
                SemaphoreGuard lock(mutex_);
                client_ = num;
            }
            tx_doc_["type"] = "auth_ok";
            sendDoc(num);
            log("HA: Home Assistant connected");
            sendStatus();
        } else {
            tx_doc_["type"] = "auth_failed";
            sendDoc(num);
        }
        return;
    }
    if (strcmp(type, "pair_start") == 0) {
        SemaphoreGuard lock(mutex_);
        pin_ = 100000 + esp_random() % 900000;
        pin_client_ = num;
        pin_started_ms_ = millis();
        return;
    }
    if (strcmp(type, "pair") == 0) {
        char pin[8];
        snprintf(pin, sizeof(pin), "%06u", (unsigned)pin_);
        const char* given = rx_doc_["pin"] | "";
        const char* key = rx_doc_["key"] | "";
        tx_doc_.clear();
        if (pin_ != 0 && num == pin_client_ && strcmp(given, pin) == 0 && strlen(key) >= 16 && strlen(key) < sizeof(key_)) {
            strlcpy(key_, key, sizeof(key_));
            prefs_.putString("key", key_);
            {
                SemaphoreGuard lock(mutex_);
                pin_ = 0;
                pin_client_ = -1;
                client_ = num;
            }
            tx_doc_["type"] = "pair_ok";
            sendDoc(num);
            log("HA: paired with Home Assistant");
        } else {
            SemaphoreGuard lock(mutex_);
            pin_ = 0;  // one attempt per PIN
            pin_client_ = -1;
            tx_doc_["type"] = "pair_failed";
            sendDoc(num);
        }
        return;
    }

    if (num != client_) {
        return;  // everything else requires authentication
    }

    // ---- Authenticated messages ----
    if (strcmp(type, "pages") == 0) {
        JsonVariantConst arr = rx_doc_["pages"];
        {
            SemaphoreGuard lock(mutex_);
            char current[16] = "";
            if (page_count_ > 0) strlcpy(current, pages_[page_index_].id, sizeof(current));
            int n = sk::parsePages(arr, pages_, sk::MAX_PAGES);
            page_count_ = n > 0 ? n : 0;
            // Stay on the same page if it still exists
            page_index_ = 0;
            for (uint8_t i = 0; i < page_count_; i++) {
                if (strcmp(pages_[i].id, current) == 0) page_index_ = i;
            }
        }
        savePages(arr);
        applyPage();
        snprintf(log_buf_, sizeof(log_buf_), "HA: received %d pages", page_count_);
        log(log_buf_);
        return;
    }

    if (strcmp(type, "page_state") == 0) {
        const char* id = rx_doc_["page"] | "";
        for (uint8_t i = 0; i < page_count_; i++) {
            if (strcmp(pages_[i].id, id) != 0) continue;
            sk::Page& p = pages_[i];
            int32_t old_min = p.min_position, old_max = p.max_position;
            float old_width = p.width_degrees, old_detent = p.detent_strength;
            int32_t local_position = p.position;
            bool had_position = p.has_position;
            {
                SemaphoreGuard lock(mutex_);
                sk::parsePage(rx_doc_.as<JsonObjectConst>(), p, true);
            }
            if (i != page_index_) break;

            uint32_t now = millis();
            bool user_busy = pending_send_ || now - last_local_change_ms_ < ECHO_SUPPRESS_MS;
            bool params_changed = old_min != p.min_position || old_max != p.max_position ||
                                  old_width != p.width_degrees || old_detent != p.detent_strength;
            if (user_busy && had_position) {
                SemaphoreGuard lock(mutex_);
                p.position = local_position;  // keep what the user is dialing in
            }
            if (params_changed) {
                applyPage();
            } else if (rx_doc_.containsKey("position") && !user_busy && p.position != knob_position_) {
                setKnobPosition(sk::clampPosition(p, p.position));
            }
            break;
        }
        return;
    }

    if (strcmp(type, "set_page") == 0) {
        int index = rx_doc_["index"] | -1;
        if (index >= 0 && index < page_count_ && index != page_index_) {
            {
                SemaphoreGuard lock(mutex_);
                page_index_ = index;
            }
            applyPage();
            tx_doc_.clear();
            tx_doc_["type"] = "page";
            tx_doc_["index"] = page_index_;
            tx_doc_["page"] = pages_[page_index_].id;
            sendDoc(client_);
        }
        return;
    }

    if (strcmp(type, "settings") == 0) {
        applySettings(rx_doc_.as<JsonObjectConst>());
        return;
    }

    if (strcmp(type, "ota") == 0) {
        strlcpy(ota_url_, rx_doc_["url"] | "", sizeof(ota_url_));
        strlcpy(ota_md5_, rx_doc_["md5"] | "", sizeof(ota_md5_));
        return;
    }
}

// ------------------------------------------------------------------------------------------
// Firmware update over HTTP (served by the Home Assistant integration)
// ------------------------------------------------------------------------------------------

void HaTask::runOta() {
    char url[sizeof(ota_url_)];
    strlcpy(url, ota_url_, sizeof(url));
    ota_url_[0] = '\0';

    auto fail = [this](const char* error) {
        snprintf(log_buf_, sizeof(log_buf_), "HA: firmware update failed: %s", error);
        log(log_buf_);
        tx_doc_.clear();
        tx_doc_["type"] = "ota_failed";
        tx_doc_["error"] = error;
        sendDoc(client_);
        SemaphoreGuard lock(mutex_);
        ota_percent_ = -1;
    };

    log("HA: firmware update starting");
    {
        SemaphoreGuard lock(mutex_);
        ota_percent_ = 0;
    }

    // Let the knob spin freely: flash writes stall the CPU and could make detents jerk.
    PB_SmartKnobConfig free_spin = config_;
    free_spin.detent_strength_unit = 0;
    free_spin.endstop_strength_unit = 0;
    free_spin.min_position = 0;
    free_spin.max_position = -1;
    motor_task_.setConfig(free_spin);

    HTTPClient http;
    http.setTimeout(10000);
    if (!http.begin(url)) {
        fail("bad url");
        applyPage();
        return;
    }
    int code = http.GET();
    if (code != 200) {
        char err[24];
        snprintf(err, sizeof(err), "HTTP %d", code);
        http.end();
        fail(err);
        applyPage();
        return;
    }
    int size = http.getSize();
    if (size <= 0 || !Update.begin(size, U_FLASH)) {
        http.end();
        fail(size <= 0 ? "unknown size" : "not enough space");
        applyPage();
        return;
    }
    if (ota_md5_[0] != '\0') {
        Update.setMD5(ota_md5_);
    }

    WiFiClient* stream = http.getStreamPtr();
    static uint8_t buf[1024];
    int written = 0;
    int last_percent = -1;
    uint32_t last_data = millis();
    while (written < size) {
        size_t avail = stream->available();
        if (avail == 0) {
            if (!http.connected() || millis() - last_data > 10000) break;
            delay(1);
            continue;
        }
        int n = stream->readBytes(buf, min(avail, sizeof(buf)));
        if (n <= 0) continue;
        if (Update.write(buf, n) != (size_t)n) break;
        written += n;
        last_data = millis();
        int percent = (int64_t)written * 100 / size;
        if (percent != last_percent) {
            last_percent = percent;
            {
                SemaphoreGuard lock(mutex_);
                ota_percent_ = percent;
            }
            if (percent % 5 == 0) {
                tx_doc_.clear();
                tx_doc_["type"] = "ota_progress";
                tx_doc_["percent"] = percent;
                sendDoc(client_);
                ws_.loop();
            }
        }
    }
    http.end();

    if (written != size || !Update.end()) {
        Update.abort();
        fail(written != size ? "download interrupted" : Update.errorString());
        applyPage();
        return;
    }
    log("HA: firmware update done, rebooting");
    tx_doc_.clear();
    tx_doc_["type"] = "ota_progress";
    tx_doc_["percent"] = 100;
    sendDoc(client_);
    delay(500);
    ESP.restart();
}

// ------------------------------------------------------------------------------------------
// Display
// ------------------------------------------------------------------------------------------

bool HaTask::formatForDisplay(const PB_SmartKnobState& state, DisplayInfo* out) {
    SemaphoreGuard lock(mutex_);

    out->status[0] = '\0';
    if (ota_percent_ >= 0) {
        strlcpy(out->title, "Aggiornamento", sizeof(out->title));
        snprintf(out->value, sizeof(out->value), "%d%%", ota_percent_);
        strlcpy(out->subtitle, "Non scollegare", sizeof(out->subtitle));
        return true;
    }
    if (pin_ != 0) {
        strlcpy(out->title, "Codice per HA", sizeof(out->title));
        snprintf(out->value, sizeof(out->value), "%06u", (unsigned)pin_);
        strlcpy(out->subtitle, "Inseriscilo in HA", sizeof(out->subtitle));
        return true;
    }

    if (!wifi_connected_) {
        strlcpy(out->status, "Connessione WiFi...", sizeof(out->status));
    } else if (key_[0] == '\0') {
        strlcpy(out->status, "Da aggiungere in HA", sizeof(out->status));
    } else if (client_ < 0) {
        strlcpy(out->status, "In attesa di HA...", sizeof(out->status));
    }

    if (page_count_ == 0) {
        strlcpy(out->title, "SmartKnob", sizeof(out->title));
        strlcpy(out->value, "--", sizeof(out->value));
        strlcpy(out->subtitle, key_[0] ? "Nessuna pagina" : device_id_, sizeof(out->subtitle));
        return true;
    }

    const sk::Page& p = pages_[page_index_];
    // Until the motor picked up the latest config, show the position we asked for.
    int32_t position = state.config.position_nonce == nonce_ ? state.current_position : config_.position;
    strlcpy(out->title, p.name, sizeof(out->title));
    sk::formatValue(p, position, out->value, sizeof(out->value));
    strlcpy(out->subtitle, p.subtitle, sizeof(out->subtitle));
    return true;
}

#endif
