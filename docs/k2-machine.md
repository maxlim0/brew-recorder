# iKape K2 Pro over BLE: what was tried

Machine: iKape K2 Pro, factory model CERA+ PCM03S-MAX (PCM03SMAXP), no display, battery.
Vendor apps: HappyGo CERA (iOS), HappyGo (Android, `com.timeyaa.flutter_coffeecup2`); CERA+ points
Android users to the latter. Protocol reference: `third_party/sprocontrol/` (recovered for the K2).
Our client: `src/ikape_k2/` (`uv run k2 ...`).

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

## Not tried yet

- `0x15` temperature reply on the Pro, `0x08` device info, `0x16` / `0x18` sets, `0x02` start/stop.
  Writes are dropped while the pump runs on the K2: always read back.
