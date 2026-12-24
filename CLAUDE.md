# brew-recorder

Hub for coffee devices over BLE (bleak): one command, `coffee`, with a BOOKOO Themis Ultra scale and an iKape K2 Pro espresso machine; recording, labeling and viewing brews. uv project, `src/` layout, Python 3.12.

## Run
- macOS: `uv run coffee <command>`: `scan`, `record <label> [--scale] [--machine]`, `plot`, `scale <action>`, `machine <action>`. See README.md.
- Checks without hardware: `uv run python -m unittest discover tests`.
- Docker works only on Linux (BlueZ over D-Bus).
- Each device accepts one BLE connection: its phone app must be disconnected.

## Where things are
- `src/coffee/`: the hub. `cli.py`: entry point. `record.py`: one recording file, one clock, any devices. `plot.py`: viewer. `device.py`: what a device must provide. The hub knows no device by name: they are listed in `devices/__init__.py`.
- `src/coffee/devices/bookoo/` (kind `scale`) and `devices/k2/` (kind `machine`): `protocol.py` packets, `cli.py` own commands, `follow.py` its part in a recording (JSONL line format in the docstring). The scale is the main device; the machine is optional next to it.
- Recording options of a device are named `--<kind>-<option>`, default None; the JSONL line types stay as they are, old recordings must keep opening.
- `docs/protocol-notes.md`: what was verified on hardware (V3.1.0 and V4.0.5), including undocumented packets.
- `docs/labeling.md`: labeling standard for recordings (fields, event vocabulary, minimum set).
- `docs/voice.md` + `experiments/predictor/`: V60 voice guide experiment (next step predicted from labeled brews; after labeling a V60 run `predict.py flow`).
- `docs/related-projects.md`: other open-source BOOKOO projects (brewd phase detection, Beanconqueror, pourover-wizard, libraries).
- `docs/ikape-k2/`: what was verified on the machine, plus the SproControl protocol reference the client was written from (MIT, unchanged copies, `sprocontrol-*`).
- `docs/firmware.md`: OTA server and firmware backup. `docs/firmware-re.md`: static analysis of the firmware, command table, risks.
- `tools/`: firmware fetch and DFU extraction; `tools/fw-re/`: reverse-engineering helpers.
- Official protocol: https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md
- `recordings/<lot>/<method>/` is the raw brew archive (lot = folder name in the owner's coffee notes; methods `espresso`, `v60`, `dzezva`, `mokka`). Record with `-o "recordings/<lot>/<method>"`. Tracked in git: commit new recordings after each brew. Recordings hold nothing that identifies the scale or the owner (no serial, no BLE address, no per-unit name suffix): keep it so.
- **Label every recording after the brew** (mandatory, unasked): labels appended to the same JSONL, standard and vocabulary in `docs/labeling.md`.

## Rules
- Never send to the scale without an explicit request: `0x09` calibrate, `0x15` shutdown, `0x20`-`0x22` factory parameters / serial number. Never flash firmware.
- Machine: never send anything but read-only queries (`coffee machine status`, `coffee record --machine`) without the owner's explicit yes for that brew; `machine set`, `machine start`, `record --machine-set` and `record --machine-stop-at` need `--yes`. Pump or heater without water / holder can damage it. Never `0x20` reset or `0x06` with `isClear=1`.
- Commands are written with response to FF12; replies come on FF12 and FF11 (powder `0x0F` arrives on FF11).
- Mark protocol findings in docs as verified on hardware or inferred, with the firmware version.
- Firmware images are untrusted downloads: static analysis only, never execute them.
