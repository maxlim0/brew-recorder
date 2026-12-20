# brew-recorder

Record, label and view coffee brews with a **BOOKOO Themis Ultra** scale.
A home brewing project, not affiliated with BOOKOO. Python client for the scale over Bluetooth LE:
live weight, flow rate and timer, brew recording, and every documented command
(tare, timer, modes, dose, auto start/stop, keep-awake, shutdown).
Built on [bleak](https://github.com/hbldh/bleak) and the
[official open protocol](https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md).

## Run with uv (macOS / Linux / Windows)

```sh
uv sync
uv run bookoo scan     # find the scale
uv run bookoo watch    # live weight / flow / timer
uv run bookoo probe    # dump GATT table + raw packets (debugging)
uv run bookoo record v60   # record a brew to recordings/*.jsonl (Ctrl+C to stop, then the viewer opens)
uv run bookoo plot     # brew viewer: weight + flow + labelled events, all recordings, offline HTML
uv run bookoo info     # firmware version and serial
```

Commands (`uv run bookoo --help` for the full list):

```sh
bookoo tare
bookoo timer start|stop|reset|tare-start
bookoo mode weight|timing|timing-auto|ratio|ratio-auto   # firmware V4.x
bookoo mode auto --v3                                    # firmware V3.x format
bookoo powder 18.5                     # dose in grams (V4)
bookoo ready on|off                    # automatic submodes (V4.0.3+)
bookoo autostop timing flow|filter|server   # automatic stop condition (V4)
bookoo keepawake | shutdown            # V4.0.1+ / V4
bookoo beep 0-3 | autooff 5-30 | smoothing on|off
```

Tested on firmware V3.1.0 and V4.0.5. V3 and V4 use different mode formats;
see [docs/protocol-notes.md](docs/protocol-notes.md).

Disconnect the BOOKOO phone app first: the scale accepts one BLE connection.
On macOS the terminal needs Bluetooth permission
(System Settings → Privacy & Security → Bluetooth).

## Run with Docker (Linux only)

Docker Desktop on macOS/Windows can't reach the host Bluetooth adapter, so use uv there.
On Linux the container talks to the host's BlueZ over D-Bus:

```sh
docker compose run --rm bookoo scan
docker compose run --rm bookoo watch
```

## Firmware backup

BOOKOO's OTA server only lists recent builds, and V3.x is already gone. To keep your own
copy of every build the server still offers (verified against the server's sha256):

```sh
python3 tools/fetch_firmware.py firmware   # firmware/ is git-ignored
```

Server addresses and API: [docs/firmware.md](docs/firmware.md).
Protocol details not covered by the official spec: [docs/protocol-notes.md](docs/protocol-notes.md).

## License

MIT. Not affiliated with BOOKOO.
