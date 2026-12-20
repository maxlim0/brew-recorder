# SproControl (vendored protocol files)

Copied unchanged from [nyx-ulrix/SproControl](https://github.com/nyx-ulrix/SproControl),
commit `694266a8f41db493c91aa79ed2c28887709f1323` (2026-12-18), MIT licence (`LICENSE` here).

| File | Upstream path | What it is |
|---|---|---|
| `PROTOCOL.md` | `PROTOCOL.md` | BLE protocol of the PCM machines as recovered from the HappyGo Android app (`com.timeyaa.flutter_coffeecup2` 1.0.6), with the Dart symbols each fact came from |
| `ble-protocol.md` | `docs/reference/ble-protocol.md` | Working reference: frames, session timing, replies, quirks, test vectors |
| `pcm_protocol.py` | `pcm_protocol.py` | Encoder / decoder with a self-check (`python pcm_protocol.py`) |

Relative links inside these files point into the upstream repository, not into this one.

Upstream verified everything on an iKape K2 (`HI-T-1292G0_…`). Our machine is a K2 Pro
(factory model CERA+ PCM03S-MAX, same `HI-T-1292G0_…` name, same GATT layout): see
`docs/k2-machine.md` for what was tried on it. Our own client is `src/ikape_k2/`; these files are
kept as the reference it was written from and are not imported.

Not copied: the Android app, widgets, browser page, media.
