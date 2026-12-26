"""Follow the scale in a recording (`coffee record --scale`): every packet, with host timestamps.

Lines it writes (`t` = seconds since recording start, it keeps running when the scale timer stops):
  {"type": "w", "t": 12.345, "ms": 0, "g": 18.1, "flow": 0.0, "bat": 80}
  {"type": "fw", "t": ..., "version": "V4.0.5"}   no serial number
  {"type": "mode", "t": ..., "mode": "timing", "timing": "manual", "ratio": "manual"}
  {"type": "powder", "t": ..., "g": 15.0}
  {"type": "auto", "t": ..., "event": "started", "ms": 0, "g": 0.0, "result": 0.0}
  {"type": "raw", "t": ..., "hex": "..."}       anything not decoded
  {"type": "conn", "t": ..., "state": "connected" | "disconnected" | "gone", "device": "BOOKOO_SC_U"}
  {"type": "beep", "t": ..., "at": 25.0, "ms": 25100}   pour signal sent (--scale-beeps)

The scale switched off ends the recording: after a disconnect it is looked for during
`--scale-grace` seconds (default 10); if it does not come back, `follow` returns (0 = keep looking
forever). A dropped link that recovers within the grace keeps recording into the same file.

Pour signals (`--scale-beeps 25,55,1:30`): one beep when the scale timer passes each offset. The
timer is started on the scale by hand before the first pour; a timer reset arms the schedule
again. The beep is the beep volume command with the volume the scale already reports, so nothing
changes on the scale (docs/protocol-notes.md, "Audible signal"); at volume 0 it is silent.

Other devices may ask for "tare" or "timer_start" (`session.scale_command`, e.g. the K2 with
--machine-auto-scale); each sent command is written as {"type": "scale_cmd", "t": ..., "cmd": "tare"}.

On firmware V4.0.1+ a keep-awake command is sent every minute, so the scale does not power off in
the middle of a long session.
"""
from __future__ import annotations

import argparse
import asyncio
from typing import TYPE_CHECKING

from bleak import BleakClient

from . import protocol as p
from .cli import find, int_range

if TYPE_CHECKING:
    from ...record import Session


def offsets(v: str) -> list[float]:
    """"25,55,1:30" -> [25.0, 55.0, 90.0]; m:ss allowed."""
    out = []
    for x in filter(None, (s.strip() for s in v.split(","))):
        try:
            m, _, sec = x.rpartition(":")
            out.append(int(m or 0) * 60 + float(sec))
        except ValueError:
            raise argparse.ArgumentTypeError(f"bad offset {x!r}: use seconds or m:ss")
    return out


def add_record_args(g) -> None:
    g.add_argument("--scale-beeps", type=offsets, metavar="25,55,1:30",
                   help="pour signals: one beep when the scale timer passes each time (seconds or m:ss)")
    g.add_argument("--scale-autooff", type=int_range(5, 30), metavar="MIN",
                   help="auto-off minutes set on the scale for the recording (default 30)")
    g.add_argument("--scale-grace", type=float, metavar="S",
                   help="after a disconnect, stop if the scale is not back in S seconds (default 10, 0 = never stop)")
    g.add_argument("--scale-target", metavar="NAME", help="address or part of the name (default: first BOOKOO)")


def record_opts(a: argparse.Namespace) -> dict:
    return {"beeps": sorted(a.scale_beeps or []), "target": a.scale_target,
            "autooff": 30 if a.scale_autooff is None else a.scale_autooff,
            "grace": 10.0 if a.scale_grace is None else a.scale_grace}


def model_name(name: str | None) -> str:
    """BLE name without the per-unit suffix: "BOOKOO_SC_U 123456" -> "BOOKOO_SC_U"."""
    return (name or "").split(" ")[0]


class Scale:
    """Packets of the scale -> lines of the recording."""

    def __init__(self, session: Session, beeps: list[float]):
        self.s = session
        self.beeps = beeps
        self.prev_ms: int | None = None
        self.volume: int | None = None
        self.beep_q: asyncio.Queue[float] = asyncio.Queue()
        self.cmd_q: asyncio.Queue[str] = asyncio.Queue()
        self.fw: int | None = None

    def on_packet(self, _, data: bytearray) -> None:
        pkt = bytes(data)
        msg = p.parse(pkt)
        t = self.s.t()
        if isinstance(msg, p.Weight):
            self.s.write({"type": "w", "t": t, "ms": msg.ms, "g": msg.grams,
                        "flow": msg.flow, "bat": msg.battery})
            self.volume = msg.beep
            self.s.timer_ms = msg.ms
            self.s.weight(t, msg.grams)
            if self.prev_ms is not None:
                for at in self.beeps:  # timer crossed an offset (a reset drops ms to 0 and re-arms)
                    if self.prev_ms < at * 1000 <= msg.ms:
                        self.beep_q.put_nowait(at)
            self.prev_ms = msg.ms
            self.s.live(f"{t:8.1f}s  {msg.grams:8.2f} g  {msg.flow:7.2f} g/s  timer {msg.ms / 1000:6.1f}s")
        elif isinstance(msg, p.Firmware):
            self.fw = msg.version
            # the serial number is not written: recordings are published, it identifies the scale
            self.s.write({"type": "fw", "t": t, "version": str(msg).split()[0]})
        elif isinstance(msg, p.ModeState):
            self.s.write({"type": "mode", "t": t, "mode": p.MODE_NAMES.get(msg.mode, msg.mode),
                        "timing": p.SUBMODE_NAMES.get(msg.timing, msg.timing),
                        "ratio": p.SUBMODE_NAMES.get(msg.ratio, msg.ratio)})
            self.s.say(str(msg))
        elif isinstance(msg, p.Powder):
            self.s.write({"type": "powder", "t": t, "g": msg.grams})
            self.s.say(str(msg))
        elif isinstance(msg, p.AutoEvent):
            self.s.write({"type": "auto", "t": t, "event": msg.name, "ms": msg.ms,
                        "g": msg.grams, "result": msg.result})
            self.s.say(str(msg))
        else:
            self.s.write({"type": "raw", "t": t, "hex": pkt.hex()})


KEEP_AWAKE_EVERY = 60  # seconds
KEEP_AWAKE_MIN_FW = 401  # V4.0.1


async def keep_awake(c: BleakClient, scale: Scale) -> None:
    await asyncio.sleep(3)  # firmware reply arrives first
    if (scale.fw or 0) < KEEP_AWAKE_MIN_FW:
        await asyncio.Event().wait()  # older firmware: nothing to do, never finish
    while True:
        await c.write_gatt_char(p.COMMAND_CHAR_UUID, p.command(p.CMD_KEEP_AWAKE), response=True)
        await asyncio.sleep(KEEP_AWAKE_EVERY)


async def beeper(c: BleakClient, scale: Scale) -> None:
    """Send one beep per queued offset: beep volume set to the current volume."""
    while True:
        at = await scale.beep_q.get()
        if not scale.volume:  # muted or unknown: nothing to send
            continue
        await c.write_gatt_char(p.COMMAND_CHAR_UUID, p.command(p.CMD_BEEP, 0, scale.volume), response=True)
        scale.s.write({"type": "beep", "t": scale.s.t(), "at": at, "ms": scale.prev_ms})
        scale.s.say(f"beep @ timer {at:g}s")


SCALE_COMMANDS = {"tare": [p.CMD_TARE], "timer_start": [p.CMD_TIMER_RESET, p.CMD_TIMER_START]}


async def commander(c: BleakClient, scale: Scale) -> None:
    """Send the tare / timer commands other devices queued (only these two kinds exist)."""
    while True:
        name = await scale.cmd_q.get()
        for cmd in SCALE_COMMANDS[name]:
            await c.write_gatt_char(p.COMMAND_CHAR_UUID, p.command(cmd), response=True)
        scale.s.write({"type": "scale_cmd", "t": scale.s.t(), "cmd": name})
        scale.s.say(f"scale {name} sent")


async def follow(session: Session, beeps: list[float], target: str | None, autooff: int, grace: float) -> None:
    """Find the scale, record until it disconnects, repeat; returns when the scale is switched off."""
    scale = Scale(session, beeps)
    connected_once = False
    while True:
        if connected_once and grace > 0:
            dev = await find(target, timeout=grace)
            if not dev:
                session.say(f"scale gone for {grace:g}s (switched off): stop")
                scale.s.write({"type": "conn", "t": scale.s.t(), "state": "gone"})
                return
        else:
            dev = await find(target)
        if not dev:
            session.say("scale not found, retrying...")
            continue
        disconnected = asyncio.Event()
        try:
            async with BleakClient(dev, disconnected_callback=lambda _: disconnected.set()) as c:
                connected_once = True
                scale.prev_ms = None  # do not beep for offsets passed while disconnected
                scale.s.write({"type": "conn", "t": scale.s.t(), "state": "connected", "device": model_name(dev.name)})
                session.say(f"scale connected: {model_name(dev.name)}")
                await c.start_notify(p.WEIGHT_CHAR_UUID, scale.on_packet)
                await c.start_notify(p.COMMAND_CHAR_UUID, scale.on_packet)
                for pkt in (p.command(p.CMD_FIRMWARE_VERSION), p.command(p.CMD_AUTO_OFF, 0, autooff)):
                    await c.write_gatt_char(p.COMMAND_CHAR_UUID, pkt, response=True)
                ka = asyncio.create_task(keep_awake(c, scale))
                bp = asyncio.create_task(beeper(c, scale))
                cm = asyncio.create_task(commander(c, scale))
                dc = asyncio.create_task(disconnected.wait())
                session.scale_command = lambda name: name in SCALE_COMMANDS and (scale.cmd_q.put_nowait(name) or True)
                try:
                    await asyncio.wait([ka, bp, cm, dc], return_when=asyncio.FIRST_COMPLETED)
                finally:
                    session.scale_command = lambda name: False
                    ka.cancel()
                    bp.cancel()
                    cm.cancel()
                    dc.cancel()
        except Exception as e:  # BLE hiccups: log and reconnect
            session.say(f"scale BLE error: {e}")
        scale.s.write({"type": "conn", "t": scale.s.t(), "state": "disconnected"})
        session.say("scale disconnected, reconnecting...")
        await asyncio.sleep(1)
