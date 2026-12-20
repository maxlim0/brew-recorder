# BLE protocol reference (iKape K2)

This is the working reference for anyone writing a client for the iKape K2: what is on the air, in
what order, with what timing, and how the machine actually behaves. It combines the spec recovered
from the vendor app ([PROTOCOL.md](../../PROTOCOL.md), which also records how each fact was found and
cites the Dart symbols) with what SproControl learned by logging real sessions.

Contents: [Transport](#1-transport) · [Frames](#2-frames) · [Session](#3-a-session-step-by-step) ·
[Commands](#4-commands) · [Replies](#5-replies) · [State machine](#6-machine-states-and-errors) ·
[Quirks](#7-quirks-every-client-must-handle) · [Test vectors](#8-test-vectors) ·
[Implementations](#9-implementations-in-this-repo) · [Unknowns](#10-unknowns)

---

## 1. Transport

| Item | Value |
|---|---|
| Advertised name | `HI-T-…` / `Hi-t-…` (owner's unit: `Hi-t-1292G0_B526`); some families `PCM…` |
| Address | May be a **random** address: keep the address *type* with the address if you reconnect without scanning |
| Service | `0000FFF0-0000-1000-8000-00805F9B34FB` |
| Write (phone → machine) | `FFF2`, **write without response only** |
| Notify (machine → phone) | `FFF1` (CCCD `2902`) |
| Security | None: no pairing, no bonding needed, no encryption, no authentication |
| Centrals | One at a time. A second phone (or the vendor app's auto-reconnect) cannot connect while one holds the link |
| MTU | Default is enough. Phone frames are ≤ 12 bytes; long replies are fragmented by the machine anyway |

Anyone in radio range who knows these frames can drive the heater and the pump. That is a property
of the machine, not something a client can fix.

## 2. Frames

### 2.1 Phone → machine

```
 byte 0   1        2        3     4     5 …
 +------+--------+--------+-----+-----+-----------+
 | 0x7F | LEN_HI | LEN_LO | CHK | CMD | DATA …    |
 +------+--------+--------+-----+-----+-----------+
 LEN = whole frame length = len(DATA) + 5, big-endian
 CHK = (sum of every other byte) & 0xFF      ← CMD and DATA included, CHK itself excluded
```

Worked example, *start Heat & Extract* (`CMD 0x02`, `DATA 01 01`):
`LEN = 7` → `7F 00 07 ?? 02 01 01`; `CHK = 7F+00+07+02+01+01 = 0x8A` → **`7F 00 07 8A 02 01 01`**.

### 2.2 Machine → phone

Same layout with header **`0x7E`**, plus two details:

- `LEN = ((b[1] & 0x3F) << 8) | b[2]`; the top two bits of `b[1]` are a **fragment status**:
  `0` single frame, `1` first, `2` middle, `3` last fragment. Each fragment is a full frame with its
  own LEN and CHK. Only the long replies (`0x06` cups, `0x08` device info) fragment in practice.
- `CMD` echoes the request's opcode. Replies to sets carry their own small payload or none.

A notification can hold **two frames back to back, or half a frame**. Never assume one notification
is one frame: append to a buffer, drop bytes until a `0x7E`, wait until `LEN` bytes are there, check
CHK, cut the frame, repeat.

```js
// the decoder in k2.html, simplified
function feed(bytes) {
  buf.push(...bytes);
  for (;;) {
    while (buf.length && buf[0] !== 0x7E) buf.shift();       // resync on the header
    if (buf.length < 3) return;
    const len = ((buf[1] & 0x3F) << 8) | buf[2];
    if (len < 5 || len >= 4096) { buf.shift(); continue; }    // not a header after all
    if (buf.length < len) return;                             // wait for the rest
    const f = buf.splice(0, len);
    const sum = f.reduce((a, b, i) => i === 3 ? a : a + b, 0) & 0xFF;
    if (sum === f[3]) onFrame(f[4], f.slice(5));              // bad checksum: dropped silently
  }
}
```

## 3. A session, step by step

```mermaid
sequenceDiagram
  autonumber
  participant P as Phone / browser
  participant K as K2
  P->>K: connect, discover FFF0
  P->>K: enable notify on FFF1 (CCCD)
  Note over P,K: wait ≥ 300 ms: writes in the first ~400 ms are dropped
  P->>K: 0x04 SET_TIME [wd, mo, d, y-2020, h, m, s]
  K-->>P: 0x04 ack
  P->>K: 0x15 GET_TEMP_SETTING (40 ms later)
  K-->>P: 0x15 [min °F, max °F, preset °F]
  P->>K: 0x17 GET_WORK_PARAM
  K-->>P: 0x17 [flow, soak, min, max, hold, min, max, ext, min, max]
  P->>K: 0x24, 0x08, 0x06 [0], 0x00
  K-->>P: 0x08 device info (2 fragments), others
  loop about once a second, from here on
    K-->>P: 0x00 status [?, battery, flags, temp °C, state, error]
  end
  P->>K: 0x16 SET_TEMP_SETTING [°F]
  P->>K: 0x15 read back
  K-->>P: 0x15 … preset = floor(°C × 1.8 + 32)
  P->>K: 0x18 SET_WORK_PARAM [flow, soak, hold, ext]
  P->>K: 0x17 read back
  K-->>P: 0x17 …
  P->>K: 0x02 SET_WORK_STATE [mode, 1]
  K-->>P: 0x02 ack, then status frames with state 1/3/5
  P->>K: 0x02 SET_WORK_STATE [mode, 0]
```

Timing that matters:

| Rule | Value | Why |
|---|---|---|
| After notify-on, before the first write | **300–350 ms** | The K2 ignores writes for ~400 ms after the CCCD write (HappyGo waits 300 ms) |
| Between writes | **40 ms** | HappyGo's gap; closer writes are sometimes dropped without an echo |
| Clock first | `0x04` before anything else | The once-a-second status push only starts after the machine has been given the time |
| First status frame | ~3 s after connect on a cold link | Ask `0x00` each second until one arrives if you need it sooner |
| Busy write (Android) | `writeCharacteristic` → 201 | The stack's queue is full; resend after ~60 ms, capped |

## 4. Commands

| Opcode | Name | DATA | Reply | Notes |
|---|---|---|---|---|
| `0x00` | GET_DEVICE_STATE | – | status (§5.1) | Also pushed unprompted ~1/s |
| `0x02` | SET_WORK_STATE | `[mode, start]` | echo | mode `0` heat only, `1` heat + extract, `2` extract only; start `1`/`0` |
| `0x04` | SET_TIME | `[weekday 1–7 (Mon=1), month, day, year−2020, h, m, s]` | ack | Send first |
| `0x06` | GET_CUPS | `[isClear]` | fragmented | `1` clears the counter; not decoded |
| `0x08` | GET_DEVICE_INFO | – | 2 fragments | Strings `0.0.2`, `0.0.1`, `30178` (versions, serial?) |
| `0x15` | GET_TEMP_SETTING | – | `[min, max, preset]` °F | K2: `100..204` °F = 38..96 °C |
| `0x16` | SET_TEMP_SETTING | `[preset °F]` | ack | **°F**, even though the status temperature is °C |
| `0x17` | GET_WORK_PARAM | – | §5.3 | Flow, pre-soak, hold, extraction and their ranges |
| `0x18` | SET_WORK_PARAM | `[flow, soak, hold, extraction]` | ack | 3 bytes if the machine's `0x17` had no extraction field |
| `0x19` | GET_TODAY_CUPS | – | – | Not used |
| `0x20` | RESET | – | – | Not used by SproControl |
| `0x23` | SET_APPOINTMENT | 6 bytes | – | Field meanings unknown |
| `0x24` | GET_APPOINTMENT | – | – | Sent in the handshake only |

### 4.1 Building a brew

The K2 has no "brew with these settings" command. A brew is three steps:

1. `0x16 [°F]` and `0x18 [flow, soak, hold, ext]` to put the settings on the machine.
2. `0x15` and `0x17` to **read them back** and compare (in °C for the temperature, §7.1).
3. `0x02 [1, 1]` (Heat & Extract), `0x02 [2, 1]` (Extract only, no heating) or `0x02 [0, 1]` (Heat only).

The machine then runs on its own: heats to the setpoint (modes 0 and 1), runs the pump for the
pre-soak, pauses for the hold, runs the pump until the extraction time is up, and reports
*complete*. `0x02 [mode, 0]` stops it at any point.

### 4.2 Purge (rinse) is a brew with other settings

There is no purge opcode. SproControl purges by writing `0x18 [flow, 0, 0, seconds]` (no pre-soak,
no hold), starting **Extract** `0x02 [2, 1]`, and writing the previous settings back afterwards.
The temperature is never touched, so a purge never heats.

## 5. Replies

`d[i]` is the payload after CMD (frame byte 5 onward).

### 5.1 `0x00` status

| `d[i]` | Field | Values |
|---|---|---|
| 0 | unknown | always `01` so far |
| 1 | battery | `d[1] & 0x7F` percent |
| 2 | flags | `0x80` charging, `0x40` full, `0x20` battery level 0 |
| 3 | water temperature | **°C** |
| 4 | state | §6 |
| 5 | error | §6 |

`7E 00 0B 02 00 01 45 02 31 00 00` → battery 69 %, not charging, 49 °C, standby, no error.

### 5.2 `0x15` temperature setting

`[min °F, max °F, preset °F]`. `7E 00 08 96 15 64 CC CB` → 100–204 °F, preset 203 °F (95 °C).

### 5.3 `0x17` work parameters

| `d[i]` | Field |
|---|---|
| 0 | flow (0 low, 1 medium, 2 high) |
| 1, 2, 3 | pre-soak value, min, max (s) |
| 4, 5, 6 | hold ("standstill") value, min, max (s) |
| 7, 8, 9 | extraction value, min, max (s); present ⇒ the machine supports the 4-byte `0x18` |
| 10, 11 | flow min, max (only if sent; else 0..2) |

`7E 00 0F DA 17 02 07 00 0A 07 00 0A FA 1E FA` → flow high, soak 7 (0–10), hold 7 (0–10), extraction 250 (30–250).

## 6. Machine states and errors

```mermaid
stateDiagram-v2
  [*] --> standby
  standby --> hotWatering: 0x02 [0,1]
  standby --> hotExtractioning: 0x02 [1,1]
  standby --> coldExtractioning: 0x02 [2,1]
  hotWatering --> hotWaterComplete: setpoint reached
  hotExtractioning --> hotExtractionComplete: extraction time up
  coldExtractioning --> coldExtractionComplete: extraction time up
  hotWatering --> standby: 0x02 [mode,0]
  hotExtractioning --> standby: 0x02 [mode,0]
  coldExtractioning --> standby: 0x02 [mode,0]
  hotWaterComplete --> standby
  hotExtractionComplete --> standby
  coldExtractionComplete --> standby
```

| State `d[4]` | Name | | Error `d[5]` | Name |
|---|---|---|---|---|
| 0 | standby | | 0 | normal |
| 1 | hotExtractioning | | 1 | dryBurning |
| 2 | hotExtractionComplete | | 2 | batteryOverheating |
| 3 | coldExtractioning | | 3 | heatingShortCircuit |
| 4 | coldExtractionComplete | | 4 | lowBatteryHot |
| 5 | hotWatering | | 5 | lowBattery |
| 6 | hotWaterComplete | | | |

The status frame has no "pump running" bit. SproControl infers the pump start: immediately for
Extract; for Heat & Extract when the water reaches the setpoint or first falls 2 °C from its peak.
The machine keeps reporting a run for about **2 s after its pump stops**, so a timer that ends on
the state change is 2 s long; SproControl back-dates the end by 2 s.

## 7. Quirks every client must handle

### 7.1 The setpoint is °F, stored as whole °C

The machine reports and accepts its preset in °F (`100..204`), but stores whole °C and reads back
`floor(°C × 1.8 + 32)`. So a write is not echoed exactly:

| You send | Machine stores | Reads back |
|---|---|---|
| 198 °F (92.2 °C) | 92 °C | 197 °F |
| 205 °F | 96 °C (clamped) | 204 °F |
| 92 (a °C value by mistake) | – (below 100, ignored) | unchanged |

Convert with `°F = round(°C × 1.8 + 32)` when sending and `°C = round((°F − 32) / 1.8)` when
comparing; compare read-backs **in °C**, never in raw bytes.

### 7.2 Writes are dropped without notice

Writes too close together, writes in the first ~400 ms after notify-on and writes while the pump
runs can vanish: no error, no echo. Every set must be read back. SproControl's policy: read back
`0x15` / `0x17` after each set; if the reply never comes, ask again (up to 4 times); if it differs,
resend the set (up to 3 times); after that show *Not accepted* and refuse to brew.

### 7.3 Ranges are advisory

The machine reports extraction as 30–250 s but stores anything from 0 to 255; SproControl allows
1–250 s for a purge. Pre-soak and hold report 0–10 s.

### 7.4 Short runs may never show as running

A short purge is often reported as `standby` the whole time. Time runs from the button press, not
from the first status frame that shows the run.

### 7.5 One link, many clients

The K2 accepts one central. The Android app and its widgets therefore pass the link between them:
the app publishes a short *hold* flag the widgets respect, and a widget tap asks the app to drop the
link and close before it connects.

## 8. Test vectors

| Action | Frame |
|---|---|
| GET_DEVICE_STATE | `7F 00 05 84 00` |
| GET_TEMP_SETTING | `7F 00 05 99 15` |
| GET_WORK_PARAM | `7F 00 05 9B 17` |
| GET_DEVICE_INFO | `7F 00 05 8C 08` |
| GET_CUPS (keep) | `7F 00 06 8B 06 00` |
| SET_TIME Tue 2026-10-13 14:30:05 | `7F 00 0C DF 04 02 0A 0D 06 0E 1E 05` |
| Heat only, start / stop | `7F 00 07 89 02 00 01` / `7F 00 07 88 02 00 00` |
| Heat & Extract, start / stop | `7F 00 07 8A 02 01 01` / `7F 00 07 89 02 01 00` |
| Extract only, start / stop | `7F 00 07 8B 02 02 01` / `7F 00 07 8A 02 02 00` |
| Setpoint 92 °C (198 °F) | `7F 00 06 61 16 C6` |
| Flow medium, soak 5, hold 3, extraction 30 | `7F 00 09 C7 18 01 05 03 1E` |
| Same, 3-byte form | `7F 00 08 A8 18 01 05 03` |
| Purge 30 s at flow high | `7F 00 09 C0 18 02 00 00 1E` |
| Status (live) | `7E 00 0B 02 00 01 45 02 31 00 00` |
| Temp setting (live) | `7E 00 08 96 15 64 CC CB` |
| Work params (live) | `7E 00 0F DA 17 02 07 00 0A 07 00 0A FA 1E FA` |

Every phone frame here was recomputed with `pcm_protocol.frame()`; the main ones and the three live replies are asserted in `python pcm_protocol.py` and `tests/page_test.html`.

## 9. Implementations in this repo

| Where | Language | What it covers |
|---|---|---|
| [`k2.html`](../../k2.html) (`frame`, `feed`, `onFrame`, read-back queue) | JS | Full client: handshake, decoder, read-back and resend, timers, purge swap |
| [`MainActivity.java`](../../android/src/com/sprocontrol/k2/MainActivity.java) | Java | GATT link for the app: scan or direct connect, notify, `write(hex)` bridge |
| [`K2Widget.java`](../../android/src/com/sprocontrol/k2/K2Widget.java) (`Tap`) | Java | Second, independent client for the widgets: frames, reassembly, ack timeouts, held link |
| [`pcm_protocol.py`](../../pcm_protocol.py) | Python | Encoder, decoder, handshake, `send()` over bleak; see [python.md](python.md) |
| [`demo/mock-k2.js`](../../demo/mock-k2.js) | JS | A simulated machine behind a fake `navigator.bluetooth`; answers every command above |

## 10. Unknowns

- `d[0]` of the status frame (always `01`; maybe a pump bit that was never seen set).
- Payloads of `0x06` cups, `0x08` device info and `0x24` / `0x23` appointment.
- The firmware update path (`UpdatePack`), which the vendor app downloads over HTTP and decrypts with AES.

If you have a K2 and find one of these, `pcm_protocol.py` plus `bleak` is the quickest way to probe
it: see [Exploring the protocol](../guides/exploring-the-protocol.md).
