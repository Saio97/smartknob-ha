# SmartKnob ↔ Home Assistant protocol (v1)

The knob runs a WebSocket server on port 80 (`ws://<knob>/ws`) and advertises itself over mDNS as
`_smartknob._tcp` with TXT records `id`, `fw`, `model`, `proto`. The Home Assistant integration
connects to it. All messages are JSON text frames with a `type` field.

The knob is a "thin client": Home Assistant decides what each page does. The knob only knows how to
render a page and how the haptics feel, so rotation stays instant even without a round trip.

## Connection and pairing

| Direction | Message | Notes |
|---|---|---|
| knob → HA | `{"type":"hello","id":"a1b2c3","fw":"0.1.0","model":"view","proto":1,"paired":true}` | sent on connect |
| HA → knob | `{"type":"auth","key":"<hex>"}` | key received at pairing |
| knob → HA | `{"type":"auth_ok"}` / `{"type":"auth_failed"}` | |
| HA → knob | `{"type":"pair_start"}` | knob shows a 6 digit PIN on the display |
| HA → knob | `{"type":"pair","pin":"123456","key":"<32 hex>"}` | knob stores the key |
| knob → HA | `{"type":"pair_ok"}` / `{"type":"pair_failed"}` | |

Only `hello`, `auth`, `pair_start` and `pair` are accepted before `auth_ok`/`pair_ok`.
Holding the knob pressed for 10 seconds forgets the key (re-pair from HA).

## Pages (HA → knob)

```json
{"type":"pages","pages":[
  {"id":"p1","name":"Luce sala","hue":30,
   "min":0,"max":20,"width":12,"detent":0.6,"endstop":1,"snap":1.1,
   "fmt":{"scale":5,"offset":0,"dec":0,"suffix":"%","zero":"OFF","labels":[]},
   "position":9,"subtitle":"Acceso"}
]}
```

- `min`/`max`: integer positions; `width`: degrees per position; `detent`, `endstop`, `snap`: haptics.
- Displayed value: `labels[position-min]` if labels exist, else `zero` if the value is 0 and `zero`
  is set, else `position*scale+offset` with `dec` decimals followed by `suffix`.
- Up to 8 pages, 8 labels per page. The knob stores the last list and shows it at boot.

`{"type":"page_state","page":"p1","position":10,"subtitle":"Acceso","min":0,"max":20}`
updates one page; every field except `page` is optional. The knob ignores `position` while the user
is turning (1.5 s after the last movement).

`{"type":"set_page","index":2}` switches page.

`{"type":"settings","led_brightness":0-255,"display_brightness":0-255,"auto_brightness":true,"detent_scale":0.0-2.0}`
(all optional, stored on the knob).

## Input (knob → HA)

| Message | When |
|---|---|
| `{"type":"input","page":"p1","position":10}` | rotation, at most every 250 ms, last value always sent |
| `{"type":"press","page":"p1","position":10}` | short press |
| `{"type":"page","index":1,"page":"p2"}` | page changed on the knob (long press) |
| `{"type":"status","rssi":-60,"uptime":1234,"heap":81234,"page":1}` | every 60 s and after auth |

## Firmware update

HA → knob: `{"type":"ota","url":"http://192.168.1.10:8123/api/smartknob/firmware/<token>","size":1139712,"md5":"<hex>"}`
knob → HA: `{"type":"ota_progress","percent":42}` … then reboots, or `{"type":"ota_failed","error":"..."}`.
