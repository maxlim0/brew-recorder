# brew-recorder

Record, label and view coffee brews with a **BOOKOO Themis Ultra** scale.
A home brewing project, not affiliated with BOOKOO. Python client for the scale over Bluetooth LE:
live weight, flow rate and timer, brew recording, and every documented command
(tare, timer, modes, dose, auto start/stop, keep-awake, shutdown).
Built on [bleak](https://github.com/hbldh/bleak) and the
[official open protocol](https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md).

Also a Bluetooth client for the **iKape K2 / K2 Pro** portable espresso machine (CERA+ PCM03S,
HappyGo app): read settings and state, set temperature, flow, pre-infusion and extraction time,
start and stop a shot. Not affiliated with iKape or CERA+. Protocol and what was verified:
[docs/ikape-k2/](docs/ikape-k2/README.md).

## Run with uv (macOS / Linux / Windows)

```sh
uv sync
uv run bookoo scan     # find the scale
uv run bookoo watch    # live weight / flow / timer
uv run bookoo probe    # dump GATT table + raw packets (debugging)
uv run bookoo record v60   # record a brew to recordings/*.jsonl (Ctrl+C to stop, then the viewer opens)
uv run bookoo record v60 --beeps 25,55,1:30   # plus one beep when the scale timer passes each pour time
uv run bookoo record espresso --k2   # espresso: also the K2 machine's settings and states, same file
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

Recording also stops by itself when the scale is switched off: after a disconnect it waits
`--reconnect-grace` seconds (default 10) for the scale to come back.

Disconnect the BOOKOO phone app first: the scale accepts one BLE connection.
On macOS the terminal needs Bluetooth permission
(System Settings → Privacy & Security → Bluetooth).

## iKape K2 / K2 Pro espresso machine

```sh
uv run k2 status                       # settings and live state (read-only)
uv run k2 set --temp 92 --flow 3 --soak 8 --pause 8 --extraction 40 --yes
uv run k2 start brew --yes             # heat + pre-infusion + pause + extraction
uv run k2 stop
```

Close the HappyGo app first: the machine accepts one BLE connection. `set` and `start` heat or
pump: check water, portafilter and cup before adding `--yes`. `set` of the work parameters is verified on
the K2 Pro (2026-12-21); temperature set and start/stop are not yet. If the machine is not found, press its
button: it sleeps with the radio off.

Next to a scale recording (optional, the scale part works the same without the machine):

```sh
uv run bookoo record espresso --k2     # machine settings at connect + every state change (read-only)
uv run bookoo record espresso --k2-set flow=3,soak=8,pause=8,extraction=40 --yes   # change, then record
```

The machine lines go into the same JSONL on the same clock (format in `src/ikape_k2/follow.py`).
The viewer draws a strip above the weight (heat-up, pre-infusion, pause, pump, inferred backwards
from the end of `brewing`) and a dashed line at the pump stop. If the machine is asleep or drops,
the recording goes on and keeps looking for it; only the scale switched off stops the recording.
`--k2-set` is sent once, on the first connection, and read back (`k2_set` line: accepted or not).
While the recording holds the machine the phone app cannot connect: change settings before, or
with `--k2-set`.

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
