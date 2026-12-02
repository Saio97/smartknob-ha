// Host test for the page parsing/formatting used by the Home Assistant link.
//   g++ -std=c++11 -DSK_HA=1 -I<ArduinoJson>/src -Ifirmware/src firmware/src/ha/pages.cpp firmware/test/ha_host/test_pages.cpp -o test_pages && ./test_pages
#include <stdio.h>
#include <string.h>
#include "ha/pages.h"

static int failures = 0;
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); failures++; } } while (0)

int main() {
    using namespace sk;
    DynamicJsonDocument doc(4096);
    deserializeJson(doc, R"({"type":"pages","pages":[
        {"id":"p1","name":"Luce sala","hue":30,"min":0,"max":20,"width":12,"detent":0.6,"endstop":1,"snap":1.1,
         "fmt":{"scale":5,"suffix":"%","zero":"OFF"},"position":9,"subtitle":"Acceso"},
        {"id":"p2","name":"Termostato","min":14,"max":60,"width":7,"fmt":{"scale":0.5,"dec":1},"position":41},
        {"id":"p3","name":"Scene","min":0,"max":2,"fmt":{"labels":["Cena","Film","Notte"]}},
        {"name":"senza id"}
    ]})");
    Page pages[MAX_PAGES];
    int n = parsePages(doc.as<JsonVariantConst>(), pages, MAX_PAGES);
    CHECK(n == 3);
    char v[24];
    formatValue(pages[0], 9, v, sizeof(v)); CHECK(strcmp(v, "45%") == 0);
    formatValue(pages[0], 0, v, sizeof(v)); CHECK(strcmp(v, "OFF") == 0);
    formatValue(pages[1], 43, v, sizeof(v)); CHECK(strcmp(v, "21.5") == 0);
    formatValue(pages[2], 1, v, sizeof(v)); CHECK(strcmp(v, "Film") == 0);
    formatValue(pages[2], 7, v, sizeof(v)); CHECK(strcmp(v, "Notte") == 0);
    CHECK(pages[0].has_position && pages[0].position == 9);
    CHECK(!pages[2].has_position);
    CHECK(clampPosition(pages[1], 100) == 60);

    deserializeJson(doc, R"({"type":"page_state","page":"p1","position":0,"subtitle":"Spento"})");
    CHECK(parsePage(doc.as<JsonObjectConst>(), pages[0], true));
    CHECK(pages[0].position == 0 && strcmp(pages[0].subtitle, "Spento") == 0);
    CHECK(strcmp(pages[0].name, "Luce sala") == 0 && pages[0].max_position == 20);

    deserializeJson(doc, R"({"id":"x","detent":99,"snap":0.1,"min":5,"max":1})");
    Page p; parsePage(doc.as<JsonObjectConst>(), p, false);
    CHECK(p.detent_strength == 5 && p.snap_point == 0.5f && p.max_position == 5);

    printf(failures ? "%d failure(s)\n" : "All page tests passed\n", failures);
    return failures ? 1 : 0;
}
