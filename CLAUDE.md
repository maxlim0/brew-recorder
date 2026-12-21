# brew-recorder

Recording, labeling and viewing coffee brews with a BOOKOO Themis Ultra scale; Python client for the scale over BLE (bleak). uv project, `src/` layout, Python 3.12.

## Run
- macOS: `uv run bookoo <command>` (`scan`, `watch`, `info`, `record <label>`, `mode`, `powder`, ...). See README.md.
- Docker works only on Linux (BlueZ over D-Bus).
- The scale accepts one BLE connection: the phone app must be disconnected.

## Where things are
- `src/bookoo_themis_ultra/protocol.py`: packet building and parsing. `cli.py`: commands. `record.py`: brew recorder (JSONL, format in its docstring).
- `docs/protocol-notes.md`: what was verified on hardware (V3.1.0 and V4.0.5), including undocumented packets.
- `docs/labeling.md`: labeling standard for recordings (fields, event vocabulary, minimum set).
- `docs/related-projects.md`: other open-source BOOKOO projects (brewd phase detection, Beanconqueror, pourover-wizard, libraries).
- `src/ikape_k2/`: client for the iKape K2 Pro espresso machine (`uv run k2 status|set|start|stop`); `follow.py` runs it next to a scale recording (`bookoo record --k2`, optional: the scale stays the main thing, the machine may be absent). `docs/ikape-k2/`: what was verified on the machine, plus the SproControl protocol reference the client was written from (MIT, unchanged copies, `sprocontrol-*`).
- `docs/firmware.md`: OTA server and firmware backup. `docs/firmware-re.md`: static analysis of the firmware, command table, risks.
- `tools/`: firmware fetch and DFU extraction; `tools/fw-re/`: reverse-engineering helpers.
- Official protocol: https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md
- `recordings/<lot>/<method>/` is the raw brew archive (lot = folder name in the owner's coffee notes; methods `espresso`, `v60`, `dzezva`, `mokka`). Record with `-o "recordings/<lot>/<method>"`. Tracked in git: commit new recordings after each brew. Recordings hold nothing that identifies the scale or the owner (no serial, no BLE address, no per-unit name suffix): keep it so.
- **Label every recording after the brew** (mandatory, unasked): labels appended to the same JSONL, standard and vocabulary in `docs/labeling.md`.

## Rules
- Never send to the scale without an explicit request: `0x09` calibrate, `0x15` shutdown, `0x20`-`0x22` factory parameters / serial number. Never flash firmware.
- Machine: never send anything but read-only queries (`k2 status`, `bookoo record --k2`) without the owner's explicit yes for that brew; `set`, `start` and `record --k2-set` need `--yes`. Pump or heater without water / holder can damage it. Never `0x20` reset or `0x06` with `isClear=1`.
- Commands are written with response to FF12; replies come on FF12 and FF11 (powder `0x0F` arrives on FF11).
- Mark protocol findings in docs as verified on hardware or inferred, with the firmware version.
- Firmware images are untrusted downloads: static analysis only, never execute them.
