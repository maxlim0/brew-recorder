# iKape K2 / K2 Pro espresso machine: Bluetooth LE protocol and control

Machine: iKape K2 Pro, factory model CERA+ PCM03S-MAX (PCM03SMAXP), no display, battery.
Vendor apps: HappyGo CERA (iOS), HappyGo (Android, `com.timeyaa.flutter_coffeecup2`); CERA+ points
Android users to the latter. Our client: `src/ikape_k2/` (`uv run k2 status|set|start|stop`).

## Protocol reference (SproControl, MIT)

Copied unchanged from [nyx-ulrix/SproControl](https://github.com/nyx-ulrix/SproControl),
commit `694266a8f41db493c91aa79ed2c28887709f1323` (2026-12-18); licence in `LICENSE-sprocontrol`.
Upstream recovered the protocol from the HappyGo Android app 1.0.6 and verified it on an iKape K2.
Relative links inside these files point into the upstream repository.

| File | Upstream path | What it is |
|---|---|---|
| `sprocontrol-PROTOCOL.md` | `PROTOCOL.md` | Protocol as recovered from the app, with the Dart symbols each fact came from |
| `sprocontrol-ble-reference.md` | `docs/reference/ble-protocol.md` | Working reference: frames, session timing, replies, quirks, test vectors |
| `sprocontrol_pcm_protocol.py` | `pcm_protocol.py` | Encoder / decoder with a self-check; reference only, not imported |

Not copied: their Android app, widgets, browser page, media.

Never put the machine's BLE address or serial number (in the `0x08` reply) into this repo.

## Verified on hardware (2026-12-20)

- Advertises as `Hi-t-1292G0_xxxx` (same family as upstream's K2). GATT: service `FFF0`,
  `FFF1` notify, `FFF2` write without response. Writing with response is refused
  (`Write Not Permitted`).
- Same frames as the K2: `7F … ` to the machine, `7E …` back. Replies seen and decoded:
  - `0x04` clock ack: `7E 00 06 89 04 01`
  - `0x00` status, pushed about once a second after the clock: battery 85 %, 29 °C, standby, no error, `d[0] = 01`
  - `0x17` work params, 12 data bytes: flow 3, pre-infusion 8 (0–10), pause 8 (0–10),
    extraction 30 (30–250), **flow range 1–15** (the K2 reports no range, meaning 0–2). Matches the
    values set in the phone app.
- **It does not always answer.** One session out of five answered (19:47). Before and after it, the
  machine accepted the connection and the notify subscription but answered nothing, whatever the
  wait after notify-on (0.5–6 s) and however many retries. The answering session came right after
  the owner had used the machine / phone app. Working guess (not verified): the controller sleeps
  while the radio stays connectable, and something on the machine wakes it. To check: press the
  machine's button, then `k2 status`.

## Later sessions the same evening (20:20–20:25)

- The phone app connected and was closed; we connected seconds later, sent the clock sync and
  status queries for 90 s: no answer. So "the app wakes it for a few minutes" is not it.
- The machine takes **one** central: while we held the link, the phone app could not find it.
- A pure listener (sending nothing) got an **unsolicited `0x08` device-info reply** 6 s after
  connecting, in two fragments that arrived shorter than their LEN field (16 of 20 bytes; the
  decoder rejects them). Not explained: possibly a late reply to the phone app's request just
  before. Nothing else came in the next 2 minutes.
- Next step: record what the phone app sends (Android HCI snoop log with the HappyGo app, which
  CERA+ names for Android) and compare with our sequence.

## Not tried yet

- `0x15` temperature reply on the Pro, `0x08` device info, `0x16` / `0x18` sets, `0x02` start/stop.
  Writes are dropped while the pump runs on the K2: always read back.
