# brew-recorder

A hub for coffee devices over Bluetooth LE: one command, `coffee`, runs each device alone or records
them together into one file, then shows the brew. A home brewing project, not affiliated with the vendors.

| Device | Command | What works |
|---|---|---|
| **BOOKOO Themis Ultra** scale | `coffee scale` | live weight, flow and timer, recording, every documented command. [Official protocol](https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md) |
| **iKape K2 / K2 Pro** espresso machine (CERA+ PCM03S, HappyGo app) | `coffee machine` | read settings and state, set temperature, flow, pre-infusion and extraction, start and stop. [What was verified](docs/ikape-k2/README.md) |

Built on [bleak](https://github.com/hbldh/bleak). A new device is one more package, see
[Adding a device](#adding-a-device).

## Run with uv (macOS / Linux / Windows)

```sh
uv sync
uv run coffee scan                             # which known devices are nearby
uv run coffee record v60 --scale               # record a brew (Ctrl+C to stop, then the viewer opens)
uv run coffee record espresso --scale --machine   # both into one file, on one clock
uv run coffee plot                             # viewer: weight, flow, labelled events, all recordings, offline HTML
uv run coffee scale watch                      # one device alone
uv run coffee machine status
```

The shape is always the same: `coffee <device> <action>` for one device, `coffee record` with one flag
per device for a brew. `--help` works at every level.

Each device accepts one BLE connection: close its phone app first. On macOS the terminal needs
Bluetooth permission (System Settings → Privacy & Security → Bluetooth).

## Recording

```sh
coffee record v60 --scale --scale-beeps 25,55,1:30      # one beep when the scale timer passes each pour time
coffee record espresso --scale --machine \
    --machine-set temp=92,flow=3,soak=8,pause=8,extraction=40 --yes   # change the machine, then record
coffee record espresso --machine                        # the machine alone (until Ctrl+C, no viewer)
```

- Pick devices with `--scale`, `--machine`; without any, the scale is recorded.
- Options of a device start with its name (`--scale-beeps`, `--machine-set`) and need its flag.
- Anything that changes the machine needs `--yes`.
- The scale is the main device: switched off, it ends the recording (after `--scale-grace` seconds,
  default 10, to survive a dropped link). The machine is optional next to it: asleep or gone, the
  recording goes on and keeps looking for it.
- `--machine-stop-at 18` (needs `--scale` and `--yes`) stops the pump when the scale reads 18 g (`k2_stop` line). Coffee keeps
  running after it, so set it below the target yield, and stay near the machine's button. Worked on the K2 Pro on 2026-12-23: standby 1.1 s after the command.
- `--machine-set` is sent once, on the first connection, and read back (`k2_set` line: accepted or not).
- The viewer draws a machine strip above the weight (heat-up, pre-infusion, pause, pump, inferred
  backwards from the end of `brewing`) and a dashed line at the pump stop.

File format: `src/coffee/record.py` and the `follow.py` of each device. Labels: [docs/labeling.md](docs/labeling.md).

## Scale alone

```sh
coffee scale watch | info | probe            # live values | firmware and serial | GATT dump (debugging)
coffee scale tare
coffee scale timer start|stop|reset|tare-start
coffee scale mode weight|timing|timing-auto|ratio|ratio-auto   # firmware V4.x
coffee scale mode auto --v3                                    # firmware V3.x format
coffee scale powder 18.5                     # dose in grams (V4)
coffee scale ready on|off                    # automatic submodes (V4.0.3+)
coffee scale autostop timing flow|filter|server   # automatic stop condition (V4)
coffee scale keepawake | shutdown            # V4.0.1+ / V4
coffee scale beep 0-3 | autooff 5-30 | smoothing on|off
```

Tested on firmware V3.1.0 and V4.0.5. V3 and V4 use different mode formats;
see [docs/protocol-notes.md](docs/protocol-notes.md).

## Espresso machine alone

```sh
coffee machine status                        # settings and live state (read-only)
coffee machine set --temp 92 --flow 3 --soak 8 --pause 8 --extraction 40 --yes
coffee machine start brew --yes              # heat + pre-infusion + pause + extraction
coffee machine stop
```

`set` and `start` heat or pump: check water, portafilter and cup before adding `--yes`. `set` of the
work parameters is verified on the K2 Pro (2026-12-21); temperature set and start/stop are not yet.
If the machine is not found, press its button: it sleeps with the radio off.

## Adding a device

1. Make a package in `src/coffee/devices/<name>/` that exports a `Device` (`src/coffee/device.py`
   describes every field): how to recognise it, its own commands, its `--<kind>-...` recording options
   and a `follow` coroutine that writes JSONL lines.
2. Add it to `DEVICES` in `src/coffee/devices/__init__.py`.

`coffee <kind>`, `coffee record --<kind>` and `coffee scan` pick it up from there. Each `kind` is one device
for now; a second scale model needs a way to choose between the two (by what `matches` finds nearby).

Checks without hardware: `uv run python -m unittest discover tests`.

## Run with Docker (Linux only)

Docker Desktop on macOS/Windows can't reach the host Bluetooth adapter, so use uv there.
On Linux the container talks to the host's BlueZ over D-Bus:

```sh
docker compose run --rm coffee scan
docker compose run --rm coffee scale watch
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

MIT. Not affiliated with BOOKOO, iKape or CERA+.
