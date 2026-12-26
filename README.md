# brew-recorder

A home coffee lab over Bluetooth LE. One command, `coffee`, records every brew from a smart scale
and an espresso machine into one file, shows it as a chart, and keeps a labeled archive of real
brews. A home brewing project, not affiliated with the vendors.

## Why

Taste alone does not say why a cup came out the way it did. With the scale and the machine recorded
on one clock, every brew leaves numbers next to the tasting notes: dose, when each pour started and
how much went in, drawdown time, yield, and for espresso the machine's phases and when the pump
stopped. Comparing brews then becomes comparing curves, and a good recipe can be repeated.

Every recording is labeled event by event (beans weighed, kettle on, cup on, pour 1, dripper off…).
The labeled archive is the base for the next step: recognizing what happens on the scale by itself.
The first use of it is a voice guide for V60 that says the next step and confirms it.

## Setup it is used on

| Role | Gear | In this project |
|---|---|---|
| Scale | BOOKOO Themis Ultra (firmware V4.0.5) | recorded over BLE: weight, flow, timer; pour signals |
| Espresso machine | iKape K2 Pro (CERA+ PCM03S, HappyGo app) | recorded and controlled over BLE |
| Pour-over | Hario V60 01, paper filter, Comandante hand grinder | V60 brews on the scale |
| Kettle | gooseneck kettle with temperature control | weighed on the scale when the water is measured |
| Espresso grinder | J-Ultra | not connected |
| Computer | a Mac, macOS `say` for the voice guide | Linux works for recording too |

## What it does

- **Record a brew**: scale and machine into one JSONL file on one clock. Pour signals: the scale
  beeps at the planned pour times. The scale switched off ends the recording by itself.
- **Control the machine**: read its settings and state, set temperature, flow, pre-infusion and
  extraction, start and stop; stop the pump at a weight read from the scale.
- **View**: an offline HTML viewer of every recording: weight, flow, labeled events, machine phases.
- **Label**: a standard for event labels appended to the recording ([docs/labeling.md](docs/labeling.md)).
- **Voice guide** (experiment): the next step of a V60 brew predicted from the labeled brews,
  spoken in headphones ([docs/voice.md](docs/voice.md)).
- **Each device alone**: every documented scale command, machine commands, firmware backup.

| Device | Command | What works |
|---|---|---|
| **BOOKOO Themis Ultra** scale | `coffee scale` | live weight, flow and timer, recording, every documented command. [Official protocol](https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md) |
| **iKape K2 / K2 Pro** espresso machine (CERA+ PCM03S, HappyGo app) | `coffee machine` | read settings and state, set temperature, flow, pre-infusion and extraction, start and stop. [What was verified](docs/ikape-k2/README.md) |

Built on [bleak](https://github.com/hbldh/bleak). A new device is one more package, see
[Adding a device](#adding-a-device).

## Install and run (uv: macOS / Linux / Windows)

```sh
uv sync
uv run coffee scan                             # which known devices are nearby
uv run coffee record v60 --scale               # record a brew; scale off (or Ctrl+C) stops it, the viewer opens
uv run coffee record espresso --scale --machine   # both into one file, on one clock
uv run coffee plot                             # viewer: weight, flow, labeled events, all recordings
uv run coffee scale watch                      # one device alone
uv run coffee machine status
```

The shape is always the same: `coffee <device> <action>` for one device, `coffee record` with one flag
per device for a brew. `--help` works at every level.

Each device accepts one BLE connection: close its phone app first. On macOS the terminal needs
Bluetooth permission (System Settings → Privacy & Security → Bluetooth).

## A brew, step by step

V60, 13 g, 200 g of water in four pours:

```sh
# 1. optional: the voice guide, started first; it waits for the new recording
python3 experiments/predictor/predict.py live --dir "recordings/<lot>/v60" --water bottled \
    --dose 13 --grind 21 --temp 93 --dripper-off 185

# 2. record; the scale beeps at 0:30, 1:07 and 1:55 of its timer
uv run coffee record v60-<lot> --scale --scale-beeps 30,67,115 -o "recordings/<lot>/v60" --no-plot
```

3. Brew. Start the scale timer at the bloom. Switch the scale off at the end: the recording stops
   10 s later.
4. Label the recording: `label` lines appended to the same file, then one `brew` line with the
   settings, pour times, yield and the taste notes ([docs/labeling.md](docs/labeling.md)).
5. `uv run coffee plot <file>`: the chart with the labels.
6. Commit the recording. After a labeled V60, `python3 experiments/predictor/predict.py flow`
   refreshes the voice guide's flow.

Espresso is the same with `--machine` next to `--scale`; see [Recording options](#recording-options) for changing the
machine's settings and stopping the pump by weight.

## Recordings

`recordings/<lot>/<method>/<date>_<time>_<label>.jsonl`: the raw archive, tracked in git. One JSON
object per line: `meta`, connection and firmware lines, scale samples (`w`, 10 per second), pour
signals, machine lines, then the labels and the `brew` summary. Nothing in a recording identifies the
scale or its owner (no serial number, no BLE address). Line format: `src/coffee/record.py` and the
`follow.py` of each device.

## Voice guide (experiment)

`experiments/predictor/predict.py` follows a live V60 recording and speaks in headphones (macOS `say`):
the next step ("Дальше: чашка"), a confirmation when the scale shows it, or its best guess when
something else happened; pours by target with the next pour time; drawdown marks. The flow of steps
and the weight of each step are learned from the labeled brews, per water (bottled water is measured
into the kettle on the scale, tap water is not). Replayed against the labeled V60 brews it gets
almost every step right with no wrong ones; rules and results in [docs/voice.md](docs/voice.md).
Phrases are in Russian.

## Recording options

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
- `--machine-auto-scale` (needs `--scale`) tares the cup 2 s after the machine starts brewing and starts the scale
  timer at the expected main pump (heat-up, soak, pause), so nothing is pressed during the shot (`scale_cmd`, `k2_auto` lines).
- The viewer draws a machine strip above the weight (heat-up, pre-infusion, pause, pump, inferred
  backwards from the end of `brewing`) and a dashed line at the pump stop.

Labels: [docs/labeling.md](docs/labeling.md).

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

## Docs

- [docs/labeling.md](docs/labeling.md): labeling standard and event vocabulary.
- [docs/voice.md](docs/voice.md): the V60 voice guide.
- [docs/protocol-notes.md](docs/protocol-notes.md): scale protocol details verified on hardware (V3.1.0, V4.0.5).
- [docs/ikape-k2/](docs/ikape-k2/README.md): the espresso machine: what was verified, protocol reference.
- [docs/firmware.md](docs/firmware.md), [docs/firmware-re.md](docs/firmware-re.md): scale OTA server, firmware backup, static analysis.
- [docs/related-projects.md](docs/related-projects.md): other open-source BOOKOO projects.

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
