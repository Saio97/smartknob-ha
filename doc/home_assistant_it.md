# SmartKnob + Home Assistant

Questa versione collega le SmartKnob View a Home Assistant tramite un'integrazione dedicata
(`custom_components/smartknob`, installabile con HACS dal repository https://github.com/Saio97/smartknob-ha). Il funzionamento è questo:

- la manopola si collega al Wi‑Fi e Home Assistant **la trova da sola**;
- la **abbini** inserendo in HA il codice di 6 cifre che compare sul display;
- le **pagine** (cosa controlla la manopola) si scelgono dall'interfaccia di HA e si possono cambiare
  in qualsiasi momento, senza ricaricare il firmware;
- **LED, luminosità del display e forza degli scatti** sono entità di HA;
- le **pressioni** e i cambi di pagina sono eventi utilizzabili nelle automazioni;
- il **firmware** si aggiorna da HA, via Wi‑Fi.

Il motore, l'aptica e la calibrazione sono quelli del firmware originale di scottbez1.

## 1. Firmware (una volta sola, via USB)

1. Copia `firmware/src/ha/user_config.example.h` in `firmware/src/ha/user_config.h` e scrivi nome
   e password del Wi‑Fi (solo 2,4 GHz). Non serve altro: niente token, niente entità.
2. Collega la manopola via USB e carica il firmware: `pio run -e view_ha -t upload`
   (da VS Code con PlatformIO: ambiente `view_ha`, poi Upload).
3. Apri il monitor seriale (`pio device monitor`) e, solo la prima volta:
   - premi **C** per calibrare motore e sensore (la manopola gira da sola: non toccarla);
   - premi **S** e segui le istruzioni per calibrare la pressione. **Senza questo passo la pressione
     non funziona** e non si può cambiare pagina.

Sul display compare "Da aggiungere in HA" con l'ID della scheda (6 caratteri).

Per l'amico basta compilare con la sua rete Wi‑Fi: tutto il resto lo configura dal suo Home Assistant.

## 2. Integrazione in Home Assistant

**Con HACS** (consigliato): HACS → menu ⋮ → **Archivi digitali personalizzati** → incolla `https://github.com/Saio97/smartknob-ha` (repository
GitHub), categoria **Integrazione** → scarica **SmartKnob** → riavvia Home Assistant.

**A mano**: copia la cartella `custom_components/smartknob` dentro la cartella `config/custom_components/`
di Home Assistant e riavvia.

Gli aggiornamenti dell'integrazione compaiono da soli in **Impostazioni → Aggiornamenti**, come per le altre
integrazioni HACS: ogni nuova versione (0.1.0, 0.2.0, ...) è una release GitHub.

Dopo il riavvio, in **Impostazioni → Dispositivi e servizi** compare "Rilevato: SmartKnob xxxxxx".
Premi **Aggiungi**: il display della manopola mostra un codice di 6 cifre, inseriscilo in HA e hai finito.
Se non viene trovata da sola: **Aggiungi integrazione → SmartKnob** e inserisci l'indirizzo IP (lo trovi nel
monitor seriale o nel router).

## Provare senza la manopola: SmartKnob virtuale

Prima che arrivino i pezzi puoi usare una manopola simulata dentro Home Assistant:

1. **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → SmartKnob → Manopola virtuale**.
2. Nella barra laterale compare **SmartKnob virtuale**: mostra il display tondo, i LED e le pagine.
   Gira con la rotella del mouse, trascinando in cerchio, con le frecce o con i pulsanti − e +.
   Un clic sul display è la pressione breve; tenendo premuto 1 secondo passi alla pagina successiva.
3. Configura le pagine come per quella vera (sezione 3). La virtuale comanda davvero le tue entità:
   girandola cambi la luce, il volume e così via.

Quando arriva la manopola vera, aggiungila e in **Configura → Copia le pagine da un'altra SmartKnob**
scegli quella virtuale. Poi puoi eliminare la virtuale.

## 3. Pagine

Nella scheda dell'integrazione premi **Configura** (l'ingranaggio). Da lì aggiungi, modifichi, riordini o
togli le pagine (massimo 8). Alla fine premi **Salva e invia alla manopola**: la manopola le riceve subito.

| Tipo | Ruotando | Premendo |
|---|---|---|
| Luce | luminosità 0–100 % (0 = spenta) | accendi/spegni |
| Interruttore | ON/OFF con scatto deciso (switch, luci, prese, input_boolean...) | accendi/spegni |
| Volume | volume di un media player | play/pausa |
| Termostato | temperatura (min, max e passo presi dal termostato) | acceso/spento |
| Tapparelle | posizione 0–100 % | stop se si muove, altrimenti apri/chiudi |
| Ventilatore | velocità | accendi/spegni |
| Numero | qualsiasi `input_number` / `number` | nessuna azione |
| Scene | scegli tra fino a 8 scene, script o automazioni | attiva quella mostrata |

Per ogni pagina puoi scegliere il nome sul display, il passo (es. 10 % invece di 5 %) e il colore dei LED.

Sulla manopola: **ruota** per cambiare il valore, **premi** per l'azione, **tieni premuto ~1 secondo** per
passare alla pagina successiva. Se qualcuno cambia una luce dall'app o da un interruttore, la manopola si
aggiorna da sola.

## 4. Entità del dispositivo

| Entità | A cosa serve |
|---|---|
| Pagina (select) | mostra e cambia la pagina attiva, anche da un'automazione |
| Luminosità LED, Luminosità display (number) | 0–100 % |
| Luminosità automatica (switch) | se attiva, il display segue la luce ambiente (scalata dalla luminosità impostata) |
| Forza degli scatti (number) | 0–200 % rispetto ai valori di ogni pagina |
| Azione (event) | `press` e `page_changed`, con la pagina e la posizione: per le automazioni |
| Firmware (update) | aggiorna la manopola da HA |
| Segnale Wi‑Fi (sensor, disattivato di default) | diagnostica |

Esempio di automazione: con la pagina "Scene" premuta, accendi anche la radio.

```yaml
triggers:
  - trigger: state
    entity_id: event.smartknob_a1b2c3_azione
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.attributes.event_type == 'press' and trigger.to_state.attributes.page == 'Scene' }}"
actions:
  - action: media_player.turn_on
    target: { entity_id: media_player.radio }
```

## 5. Aggiornare il firmware da Home Assistant

1. In `platformio.ini`, ambiente `view_ha`, aumenta `SK_FW_VERSION` (es. `0.1.1`) e compila:
   `pio run -e view_ha`. Il file pronto finisce in `dist/smartknob-view-0.1.1.bin`.
2. Copia il file nella cartella `smartknob_firmware` della configurazione di Home Assistant
   (`/config/smartknob_firmware/`, creala se non esiste; va bene l'add-on Samba o File editor).
3. Entro un'ora (o subito, ricaricando l'integrazione) HA mostra l'aggiornamento: premi **Installa**.
   Il display mostra la percentuale e poi la manopola si riavvia.

Serve che in **Impostazioni → Sistema → Rete** l'indirizzo locale di Home Assistant sia `http://...`:
la manopola scarica il firmware da lì e non supporta https.

Il file contiene anche la password del Wi‑Fi con cui è stato compilato: per le manopole dell'amico
compila un file con la sua rete.

## Problemi comuni

| Sul display | Causa |
|---|---|
| "Connessione WiFi..." fisso | SSID o password errati, oppure rete a 5 GHz |
| "Da aggiungere in HA" | manopola non ancora abbinata: aggiungila da Dispositivi e servizi |
| "In attesa di HA..." | abbinata ma HA non è collegato (HA spento, integrazione disattivata, IP cambiato) |
| "Entita non trovata" sotto il valore | l'entità della pagina è stata rinominata o rimossa: modifica la pagina |
| "Non disponibile" sotto il valore | l'entità esiste ma è offline in HA |

**Azzerare l'abbinamento**: tieni premuta la manopola per 10 secondi (senti due scatti). HA chiederà di
abbinarla di nuovo con un nuovo codice.

Il monitor seriale mostra tutti i messaggi della manopola con il prefisso `HA:`.

## Note tecniche

- Protocollo tra manopola e HA: [`doc/ha_protocol.md`](ha_protocol.md).
- Firmware: `firmware/src/ha/` (`ha_task.*` Wi‑Fi, server WebSocket, mDNS, abbinamento, aggiornamenti;
  `pages.*` formato delle pagine, testabile sul PC con `firmware/test/ha_host/test_pages.cpp`).
- Integrazione: `custom_components/smartknob/` (`pages.py` contiene tutta la logica entità → manopola).
  Test: `pip install pytest-homeassistant-custom-component && pytest`.
- Il firmware occupa circa 1,15 MB sugli 1,25 MB della partizione app.
- Comunicazione in chiaro sulla rete locale. La manopola accetta comandi solo da chi conosce la chiave
  scambiata durante l'abbinamento.
