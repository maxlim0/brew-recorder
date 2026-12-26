"""Record a brew: one JSONL file, one clock, any number of devices (`coffee record`).

One JSON object per line. The hub itself writes:
  {"type": "meta", ...}                         first line: label, start time, devices, planned pour signals
  {"type": "mark", "t": ..., "text": "..."}     Enter in the terminal (optional)
Every other line comes from a device, see the docstring of its `follow.py`
(devices/bookoo/follow.py for the scale, devices/k2/follow.py for the espresso machine).

`t` is seconds since recording start (host clock), the same for all devices.

Nothing that identifies a device or its owner is written (no serial number, no BLE address, no
per-unit suffix of the BLE name): recordings are meant to be published.

The first selected device is the main one: when it ends (the scale switched off), the recording ends.
The others are optional: missing, asleep or failing, they never stop or hold up the recording.

Stop with Ctrl+C (or SIGTERM) at any moment, also while scanning or reconnecting; a second Ctrl+C
exits without waiting for the BLE disconnect. After the stop the brew viewer (`coffee plot`) opens
on this recording; `--no-plot` turns that off.
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from .device import Device

STOP_TIMEOUT = 5  # seconds


class Session:
    """The open recording, as the devices see it."""

    def __init__(self, path: Path):
        self.path = path
        self.f = path.open("a", buffering=1)  # line-buffered: safe if killed
        self.t0 = time.monotonic()
        self.last_live = ""
        self.on_weight: list[Callable[[float, float], None]] = []  # other devices listen to the scale here
        self.timer_ms = 0  # the scale timer, as last read
        self.scale_command: Callable[[str], bool] = lambda name: False  # set while a scale is connected

    def t(self) -> float:
        return round(time.monotonic() - self.t0, 3)

    def write(self, obj: dict) -> None:
        self.f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def weight(self, t: float, grams: float) -> None:
        """A scale reports every reading here."""
        for listener in list(self.on_weight):
            listener(t, grams)

    def say(self, text: str) -> None:
        print(f"\n  {text}", flush=True)

    def live(self, text: str) -> None:
        """The one line that is redrawn in place (the main device's readout)."""
        if text != self.last_live:
            print("\r" + text + "   ", end="", flush=True)
            self.last_live = text

    def mark(self, text: str) -> None:
        self.write({"type": "mark", "t": self.t(), "text": text})
        self.say(f"mark @ {self.t():.1f}s {text!r}")


async def guarded(device: Device, session: Session, opts: dict) -> None:
    try:
        await device.follow(session, **opts)
    except Exception as e:  # e.g. Mac Bluetooth off
        session.say(f"{device.kind} failed: {e}")


async def record(label: str, out_dir: Path, devices: list[tuple[Device, dict]], show_plot: bool = True) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in label) or "session"
    path = out_dir / f"{stamp}_{safe}.jsonl"
    session = Session(path)
    meta = {"type": "meta", "label": label, "started": datetime.now().isoformat(timespec="seconds"),
            "devices": {d.kind: d.model for d, _ in devices}}
    for _, opts in devices:
        if opts.get("beeps"):  # the pour plan belongs to the brew; other options are not written
            meta["beeps"] = opts["beeps"]
    session.write(meta)
    print(f"Recording {' + '.join(d.kind for d, _ in devices)} to {path}\n"
          "Enter = add mark (optional text), Ctrl+C = stop.\n", flush=True)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def on_signal() -> None:
        if stop.is_set():  # second Ctrl+C: give up on a clean BLE disconnect
            session.f.close()
            print(f"\nforced stop, saved {path}")
            os._exit(130)
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, on_signal)
    if sys.stdin.isatty():
        loop.add_reader(sys.stdin, lambda: session.mark(sys.stdin.readline().strip()))

    # Scanning, connecting and reconnect pauses do not watch `stop` themselves,
    # so every device runs as a task that is cancelled on stop.
    tasks = [asyncio.create_task(guarded(d, session, opts)) for d, opts in devices]
    stopper = asyncio.create_task(stop.wait())
    await asyncio.wait([tasks[0], stopper], return_when=asyncio.FIRST_COMPLETED)
    for t in (*tasks, stopper):
        t.cancel()
    # Let BleakClient disconnect cleanly, but never hang on it.
    await asyncio.wait(tasks, timeout=STOP_TIMEOUT)

    session.f.close()
    print(f"\nSaved {path}")
    if show_plot:  # open the brew viewer on this recording
        from .plot import plot
        try:
            plot(path, None, open_browser=True)
        except (SystemExit, Exception) as e:  # never lose the recording over a chart
            print(f"plot skipped: {e}")
