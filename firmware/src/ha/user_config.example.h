// =====================================================================================
//  SmartKnob + Home Assistant: configurazione della manopola
//
//  1. Copia questo file in "user_config.h" nella stessa cartella (firmware/src/ha/).
//     user_config.h e' nel .gitignore, cosi' la password del Wi-Fi non finisce su GitHub.
//  2. Compila e carica con:  pio run -e view_ha -t upload
//
//  Tutto il resto (pagine, entita', luminosita', aggiornamenti) si gestisce da Home Assistant
//  con l'integrazione SmartKnob: la manopola compare da sola in Impostazioni > Dispositivi.
// =====================================================================================
#pragma once

// ----- Wi-Fi (solo 2,4 GHz) -----
#define SK_WIFI_SSID "NomeReteWiFi"
#define SK_WIFI_PASSWORD "PasswordWiFi"

// Nome in rete (facoltativo). Se lo commenti diventa "smartknob-xxxxxx" con l'ID della scheda.
// #define SK_HOSTNAME "smartknob-soggiorno"

// Aggiornamenti via Wi-Fi da PlatformIO (facoltativo, per chi sviluppa).
// Gli aggiornamenti normali si fanno da Home Assistant e non hanno bisogno di questa riga.
// #define SK_OTA_PASSWORD "cambiami"
