"""Record a whole brewing session: every packet from the scale, with host timestamps.

One JSON object per line (JSONL):
  {"type": "meta", ...}                         first line: label, device, start time
  {"type": "w", "t": 12.345, "ms": 0, "g": 18.1, "flow": 0.0, "bat": 80}
  {"type": "fw", "t": ..., "version": "V4.0.5"}   no serial number
  {"type": "mode", "t": ..., "mode": "timing", "timing": "manual", "ratio": "manual"}
  {"type": "powder", "t": ..., "g": 15.0}
  {"type": "auto", "t": ..., "event": "started", "ms": 0, "g": 0.0, "result": 0.0}
  {"type": "raw", "t": ..., "hex": "..."}       anything not decoded
  {"type": "mark", "t": ..., "text": "..."}     Enter in the terminal (optional)
  {"type": "conn", "t": ..., "state": "connected" | "disconnected", "device": "BOOKOO_SC_U"}
  {"type": "beep", "t": ..., "at": 25.0, "ms": 25100}   pour signal sent (--beeps)
  {"type": "k2...", ...}                        espresso machine lines (--k2), see ikape_k2/follow.py

Nothing that identifies the scale or its owner is written (no serial number, no
BLE address, the per-unit suffix of the BLE name is cut off): recordings are
meant to be published.

`t` is seconds since recording start (host clock), so it keeps running even when
the scale timer is stopped or reset. Stop with Ctrl+C (or SIGTERM) at any moment,
also while scanning or reconnecting; a second Ctrl+C exits without waiting for
the BLE disconnect. After the stop the brew viewer (`bookoo plot`) opens on this
recording; `--no-plot` turns that off.

The scale switched off also stops the recording: after a disconnect the recorder
looks for the scale for `--reconnect-grace` seconds (default 10) and stops if it
does not come back (0 = keep reconnecting forever). A dropped link that recovers
within the grace keeps recording into the same file.

Pour signals (`--beeps 25,55,90`): one beep when the scale timer passes each
offset, in seconds. The timer is started on the scale by hand before the first
pour; a timer reset arms the schedule again. The beep is the beep volume command
with the volume the scale already reports, so nothing changes on the scale
(docs/protocol-notes.md, "Audible signal"); at volume 0 it is silent.

Espresso machine (`--k2`, optional): the same process also follows the iKape K2 and writes its
settings and state changes into this file on the same clock (ikape_k2/follow.py). Read-only unless
`--k2-set temp=92,flow=3,soak=8,pause=8,extraction=40 --yes` is given: those are sent once, on the
first connection to the machine, and read back. The machine missing or dropping never stops or
holds up the scale recording; only the scale switched off stops it. Wake the machine with its
button first; while it is held the phone app cannot connect to it.

On firmware V4.0.1+ a keep-awake command is sent every minute, so the scale does
not power off in the middle of a long session.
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

from bleak import BleakClient

from . import protocol as p
from .cli import find


def model_name(name: str | None) -> str:
    """BLE name without the per-unit suffix: "BOOKOO_SC_U 123456" -> "BOOKOO_SC_U"."""
    return (name or "").split(" ")[0]


class Recorder:
    def __init__(self, path: Path, label: str, beeps: list[float] | None = None):
        self.path = path
        self.beeps = sorted(beeps or [])
        self.prev_ms: int | None = None
        self.volume: int | None = None
        self.beep_q: asyncio.Queue[float] = asyncio.Queue()
        self.f = path.open("a", buffering=1)  # line-buffered: safe if killed
        self.t0 = time.monotonic()
        self.label = label
        self.last_line = ""
        self.fw: int | None = None

    def t(self) -> float:
        return round(time.monotonic() - self.t0, 3)

    def write(self, obj: dict) -> None:
        self.f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def on_packet(self, _, data: bytearray) -> None:
        pkt = bytes(data)
        msg = p.parse(pkt)
        t = self.t()
        if isinstance(msg, p.Weight):
            self.write({"type": "w", "t": t, "ms": msg.ms, "g": msg.grams,
                        "flow": msg.flow, "bat": msg.battery})
            self.volume = msg.beep
            if self.prev_ms is not None:
                for at in self.beeps:  # timer crossed an offset (a reset drops ms to 0 and re-arms)
                    if self.prev_ms < at * 1000 <= msg.ms:
                        self.beep_q.put_nowait(at)
            self.prev_ms = msg.ms
            line = f"{t:8.1f}s  {msg.grams:8.2f} g  {msg.flow:7.2f} g/s  timer {msg.ms / 1000:6.1f}s"
            if line != self.last_line:
                print("\r" + line + "   ", end="", flush=True)
                self.last_line = line
        elif isinstance(msg, p.Firmware):
            self.fw = msg.version
            # the serial number is not written: recordings are published, it identifies the scale
            self.write({"type": "fw", "t": t, "version": str(msg).split()[0]})
        elif isinstance(msg, p.ModeState):
            self.write({"type": "mode", "t": t, "mode": p.MODE_NAMES.get(msg.mode, msg.mode),
                        "timing": p.SUBMODE_NAMES.get(msg.timing, msg.timing),
                        "ratio": p.SUBMODE_NAMES.get(msg.ratio, msg.ratio)})
            print(f"\n  {msg}")
        elif isinstance(msg, p.Powder):
            self.write({"type": "powder", "t": t, "g": msg.grams})
            print(f"\n  {msg}")
        elif isinstance(msg, p.AutoEvent):
            self.write({"type": "auto", "t": t, "event": msg.name, "ms": msg.ms,
                        "g": msg.grams, "result": msg.result})
            print(f"\n  {msg}")
        else:
            self.write({"type": "raw", "t": t, "hex": pkt.hex()})

    def mark(self, text: str) -> None:
        self.write({"type": "mark", "t": self.t(), "text": text})
        print(f"\n  mark @ {self.t():.1f}s {text!r}")


KEEP_AWAKE_EVERY = 60  # seconds
KEEP_AWAKE_MIN_FW = 401  # V4.0.1


async def keep_awake(c: BleakClient, rec: Recorder) -> None:
    await asyncio.sleep(3)  # firmware reply arrives first
    if (rec.fw or 0) < KEEP_AWAKE_MIN_FW:
        await asyncio.Event().wait()  # older firmware: nothing to do, never finish
    while True:
        await c.write_gatt_char(p.COMMAND_CHAR_UUID, p.command(p.CMD_KEEP_AWAKE), response=True)
        await asyncio.sleep(KEEP_AWAKE_EVERY)


async def beeper(c: BleakClient, rec: Recorder) -> None:
    """Send one beep per queued offset: beep volume set to the current volume."""
    while True:
        at = await rec.beep_q.get()
        if not rec.volume:  # muted or unknown: nothing to send
            continue
        await c.write_gatt_char(p.COMMAND_CHAR_UUID, p.command(p.CMD_BEEP, 0, rec.volume), response=True)
        rec.write({"type": "beep", "t": rec.t(), "at": at, "ms": rec.prev_ms})
        print(f"\n  beep @ timer {at:g}s")


async def record(label: str, out_dir: Path, target: str | None, autooff: int,
                 show_plot: bool = True, beeps: list[float] | None = None,
                 reconnect_grace: float = 10.0, k2: bool = False, k2_set: dict | None = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in label) or "session"
    path = out_dir / f"{stamp}_{safe}.jsonl"
    rec = Recorder(path, label, beeps)
    meta = {"type": "meta", "label": label, "started": datetime.now().isoformat(timespec="seconds")}
    if beeps:
        meta["beeps"] = sorted(beeps)
    if k2:
        meta["k2"] = True
    rec.write(meta)
    print(f"Recording to {path}\nEnter = add mark (optional text), Ctrl+C = stop.\n")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def on_signal() -> None:
        if stop.is_set():  # second Ctrl+C: give up on a clean BLE disconnect
            rec.f.close()
            print(f"\nforced stop, saved {path}")
            os._exit(130)
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, on_signal)
    if sys.stdin.isatty():
        loop.add_reader(sys.stdin, lambda: rec.mark(sys.stdin.readline().strip()))

    # Scanning, connecting and reconnect pauses do not watch `stop` themselves,
    # so the whole session runs as one task that is cancelled on stop.
    session = asyncio.create_task(sessions(rec, target, autooff, reconnect_grace))
    stopper = asyncio.create_task(stop.wait())
    machine = None
    if k2:
        from ikape_k2.follow import follow
        machine = asyncio.create_task(follow(rec.write, rec.t, k2_set, say=lambda s: print(f"\n  {s}")))
    await asyncio.wait([session, stopper], return_when=asyncio.FIRST_COMPLETED)
    if session.done() and not session.cancelled() and session.exception():
        print(f"\nscale session failed: {session.exception()}")  # e.g. Mac Bluetooth off
    session.cancel()
    tasks = [session]
    if machine:
        machine.cancel()
        tasks.append(machine)
    # Let BleakClient disconnect cleanly, but never hang on it.
    await asyncio.wait(tasks, timeout=STOP_TIMEOUT)

    rec.f.close()
    print(f"\nSaved {path}")
    if show_plot:  # open the brew viewer on this recording
        from .plot import plot
        try:
            plot(path, None, open_browser=True)
        except (SystemExit, Exception) as e:  # never lose the recording over a chart
            print(f"plot skipped: {e}")


STOP_TIMEOUT = 5  # seconds


async def sessions(rec: Recorder, target: str | None, autooff: int,
                   reconnect_grace: float = 10.0) -> None:
    """Find the scale, record until it disconnects, repeat.

    Before the first connection it keeps looking. After a disconnect it looks for
    `reconnect_grace` seconds and returns (= stop) if the scale is gone, i.e.
    switched off. reconnect_grace 0: keep looking until cancelled.
    """
    connected_once = False
    while True:
        if connected_once and reconnect_grace > 0:
            dev = await find(target, timeout=reconnect_grace)
            if not dev:
                print(f"\nscale gone for {reconnect_grace:g}s (switched off): stop")
                rec.write({"type": "conn", "t": rec.t(), "state": "gone"})
                return
        else:
            dev = await find(target)
        if not dev:
            print("scale not found, retrying...")
            continue
        disconnected = asyncio.Event()
        try:
            async with BleakClient(dev, disconnected_callback=lambda _: disconnected.set()) as c:
                connected_once = True
                rec.prev_ms = None  # do not beep for offsets passed while disconnected
                rec.write({"type": "conn", "t": rec.t(), "state": "connected", "device": model_name(dev.name)})
                print(f"connected to {dev.name}")
                await c.start_notify(p.WEIGHT_CHAR_UUID, rec.on_packet)
                await c.start_notify(p.COMMAND_CHAR_UUID, rec.on_packet)
                for pkt in (p.command(p.CMD_FIRMWARE_VERSION), p.command(p.CMD_AUTO_OFF, 0, autooff)):
                    await c.write_gatt_char(p.COMMAND_CHAR_UUID, pkt, response=True)
                ka = asyncio.create_task(keep_awake(c, rec))
                bp = asyncio.create_task(beeper(c, rec))
                dc = asyncio.create_task(disconnected.wait())
                try:
                    await asyncio.wait([ka, bp, dc], return_when=asyncio.FIRST_COMPLETED)
                finally:
                    ka.cancel()
                    bp.cancel()
                    dc.cancel()
        except Exception as e:  # BLE hiccups: log and reconnect
            print(f"\nBLE error: {e}")
        rec.write({"type": "conn", "t": rec.t(), "state": "disconnected"})
        print("\ndisconnected, reconnecting...")
        await asyncio.sleep(1)
