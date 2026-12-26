"""Follow the K2 in a recording (`coffee record --machine`): settings, optional settings change, states.

Next to the scale the machine is optional: when it is asleep, gone or drops the link, the recording
goes on and this keeps looking for it. Alone (`--machine` without `--scale`) it records until Ctrl+C;
the viewer needs weight data, so it does not show such a file. Lines it writes:

  {"type": "k2_conn", "t": ..., "state": "connected" | "disconnected"}
  {"type": "k2_settings", "t": ..., "temp_c": 92, "flow": 3, "soak": 8, "pause": 8, "extraction": 40}
  {"type": "k2_set", "t": ..., "want": {...}, "accepted": true, "bad": []}
  {"type": "k2", "t": ..., "state": "brewing", "temp_c": 86}     on every state change only
  {"type": "k2_stop", "t": ..., "at": 18.0, "g": 18.2, "sent": 1, "ok": true}     --machine-stop-at
  {"type": "k2_temp", "t": ..., "temp_c": 89}     while brewing, on every change (to learn the heat-up)
  {"type": "k2_auto", "t": ..., "cmd": "timer_start", "why": "due" | "flow", "due": 32.4}

Scale autopilot (`--machine-auto-scale`, needs --scale): the owner tares the cup before the main pump
and starts the scale timer on it; this does it instead. Tare 2 s after the machine starts brewing (it
heats first, nothing drips yet), so pre-infusion drips count in the yield; the timer at the expected
main pump start minus 1.5 s: heat-up 4.6 + 1.6 s per degree from the start temperature to the set one (fits five
shots of 22-26 Dec within about 1 s), then soak and pause. If the scale shows a steady stream earlier
(+0.8 g in each of two seconds), the timer starts then. Nothing is sent if the scale timer already runs.

The end of `brewing` is the pump stop. The machine does not report its pump phases: pre-infusion,
pause and main pump are inferred from that end and the settings (the viewer draws them).
Battery and temperature between state changes are not written. Machine errors are printed, not written.

Stop by weight (`--machine-stop-at 18`, needs a scale in the same recording and --yes): while the
machine is brewing and the scale reads the target for a moment, the stop command is sent and repeated
until the machine leaves `brewing`. Coffee keeps running into the cup after that. It works only after
the scale has read about zero during the brew (cup tared) and while the machine is connected: stay
near the button.

Everything else is read-only (plus the clock sync the vendor app also sends) unless `want` is given;
`want` (`--machine-set temp=92,flow=3,...`) is sent once per recording, on the first connection, only
with the owner's yes (--yes), and read back.
The machine sleeps with its radio off: press its button before the brew. While this holds the link
the phone app cannot connect.
"""
from __future__ import annotations

import argparse
import asyncio
import time
from typing import TYPE_CHECKING

from bleak import BleakClient, BleakScanner

from . import protocol as k
from .cli import Machine, flat, is_machine, parse_settings

if TYPE_CHECKING:
    from ...record import Session

LEAD_S = 1.5  # timer this much before the expected main pump (owner, 26-12: a bit earlier)
POLL_S = 3.0  # ask for the state if the machine has not pushed one for this long
SCAN_S = 15.0
STOP_TRIES = 6
STOP_WAIT_S = 1.5  # the machine pushes its state about once a second


class StopAt:
    """Has the shot reached the target? Fed with every scale reading.

    Short spikes (a finger on the tare or timer button) and a hand or an untared cup on the scale must
    not stop the pump: the reading has to stay in the window for HOLD_S, after it was near zero."""

    HOLD_S = 0.4
    WINDOW_G = 10.0
    ZERO_G = 3.0

    def __init__(self, target: float):
        self.target = target
        self.reset()

    def reset(self) -> None:
        self.tared = False
        self.since: float | None = None

    def reached(self, t: float, g: float) -> bool:
        if abs(g) <= self.ZERO_G:
            self.tared = True
        if not self.tared or not self.target <= g <= self.target + self.WINDOW_G:
            self.since = None
            return False
        if self.since is None:
            self.since = t
        return t - self.since >= self.HOLD_S


def add_record_args(g) -> None:
    g.add_argument("--machine-set", metavar="temp=92,flow=3,...",
                   help="change settings once at the first connection (temp, flow, soak, pause, extraction); needs --yes")
    g.add_argument("--machine-stop-at", metavar="G", type=float,
                   help="stop the pump when the scale reads G grams (coffee still runs after it); needs --scale and --yes")
    g.add_argument("--machine-auto-scale", action="store_true",
                   help="tare the cup when the machine starts and start the scale timer at the main pump; needs --scale")


def record_opts(a: argparse.Namespace) -> dict:
    stop_at = a.machine_stop_at
    if stop_at is not None:
        if not 5 <= stop_at <= 100:
            raise ValueError("--machine-stop-at: use 5 to 100 g")
        if not a.scale:
            raise ValueError("--machine-stop-at needs --scale")
        if not a.yes:
            raise ValueError("--machine-stop-at stops the machine: add --yes")
    auto = bool(getattr(a, "machine_auto_scale", False))
    if auto and not a.scale:
        raise ValueError("--machine-auto-scale needs --scale")
    if a.machine_set is None:
        return {"want": None, "stop_at": stop_at, "auto_scale": auto}
    want = parse_settings(a.machine_set)
    if not want:
        raise ValueError("--machine-set is empty")
    if not a.yes:
        raise ValueError("--machine-set changes the machine: add --yes")
    return {"want": want, "stop_at": stop_at, "auto_scale": auto}


def main_pump_due(start_c: float, s: dict) -> float:
    """Seconds from `brewing` to the main pump: heat-up, soak, pause (fit on 22-26 Dec shots)."""
    return 4.6 + 1.6 * max(0, s["temp_c"] - start_c) + s["soak"] + s["pause"]


async def follow(session: Session, want: dict | None = None, stop_at: float | None = None,
                 auto_scale: bool = False) -> None:
    """Runs until cancelled."""
    write, now, say = session.write, session.t, session.say
    applied = not want
    said = ""

    def once(msg: str) -> None:  # the same complaint every 10-20 s would bury the scale readout
        nonlocal said
        if msg != said:
            say(msg)
            said = msg

    while True:
        dev = await BleakScanner.find_device_by_filter(is_machine, timeout=SCAN_S)
        if not dev:
            once("K2 not found (radio off: press its button); still looking")
            continue
        gone = asyncio.Event()
        linked = False
        try:
            async with BleakClient(dev, timeout=20, disconnected_callback=lambda _: gone.set()) as c:
                m = Machine(c)
                await m.start()
                linked = True
                said = ""
                write({"type": "k2_conn", "t": now(), "state": "connected"})
                t, p = await m.settings()
                current = flat(t, p)
                write({"type": "k2_settings", "t": now(), **current})
                say("K2 " + settings_text(flat(t, p)))
                if not applied:
                    applied = True  # once per recording, also if it fails
                    try:
                        t, p, bad = await m.apply(want, t, p)
                        write({"type": "k2_set", "t": now(), "want": want, "accepted": not bad, "bad": bad})
                        current = flat(t, p)
                        write({"type": "k2_settings", "t": now(), **current})
                        say(f"K2 set {'NOT ACCEPTED: ' + ', '.join(bad) if bad else 'accepted'}: "
                            + settings_text(flat(t, p)))
                    except ValueError as e:
                        write({"type": "k2_set", "t": now(), "want": want, "accepted": False, "bad": [str(e)]})
                        say(f"K2 set refused, nothing sent: {e}")
                await watch_state(m, session, gone, stop_at, current if auto_scale else None)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # BLE hiccups, silence: log and look again
            once(f"K2: {e}; press its button, still trying")
        if linked:
            write({"type": "k2_conn", "t": now(), "state": "disconnected"})
            say("K2 disconnected; looking for it again")
        await asyncio.sleep(1)


async def stop_pump(m: Machine, session: Session, at: float, g: float, brewing) -> None:
    """Send stop until the machine leaves `brewing`."""
    t, ok, sent = session.t(), False, 0
    session.say(f"K2 stop sent at {g:.1f} g")
    try:
        while sent < STOP_TRIES and not ok:
            # a shot started by the button should be mode "brew"; the others only in case it is not
            mode = (k.HEAT_EXTRACT, k.HEAT_EXTRACT, k.EXTRACT)[sent % 3]
            sent += 1
            await m.c.write_gatt_char(k.WRITE_UUID, k.work_state(mode, False), response=False)
            await m.c.write_gatt_char(k.WRITE_UUID, k.frame(k.GET_STATE), response=False)
            end = time.monotonic() + STOP_WAIT_S
            while time.monotonic() < end and not ok:
                await asyncio.sleep(0.05)
                ok = not brewing()
    except Exception as e:  # link lost
        session.say(f"K2: {e}")
    session.write({"type": "k2_stop", "t": t, "at": at, "g": g, "sent": sent, "ok": ok})
    session.say("K2 stopped by weight" if ok else "K2 STOP FAILED: press its button")


async def autopilot(session: Session, start_c: float, settings: dict, brewing) -> None:
    """Tare after the start, timer at the main pump (or at the main flow if it comes first)."""
    t0, due = session.t(), main_pump_due(start_c, settings)
    await asyncio.sleep(2.0)
    if not brewing() or session.timer_ms > 0:
        return
    session.scale_command("tare")
    session.write({"type": "k2_auto", "t": session.t(), "cmd": "tare"})
    await asyncio.sleep(1.0)  # the tare lands
    seen: list[tuple[float, float]] = []
    flow = asyncio.Event()

    def on_weight(t: float, g: float) -> None:
        seen.append((t, g))
        def at(dt: float) -> float | None:
            near = [x for tt, x in seen if t - dt - 0.15 <= tt <= t - dt + 0.15]
            return near[0] if near else None

        a1, a2 = at(1.0), at(2.0)
        peak = max(x for tt, x in seen if tt >= t - 2.0)
        # a stream: +0.8 g in each of the last two seconds and no higher reading in between (a hand
        # or a button press is a spike); on 22-26 Dec it never fired before the owner's timer
        if a1 is not None and a2 is not None and g - a1 >= 0.8 and a1 - a2 >= 0.8 and peak <= g + 0.5 and g < 40:
            flow.set()

    session.on_weight.append(on_weight)
    try:
        left = t0 + due - LEAD_S - session.t()  # early enough for the scale to take the command
        try:
            await asyncio.wait_for(flow.wait(), max(0.0, left))
            why = "flow"
        except TimeoutError:
            why = "due"
        if brewing() and session.timer_ms == 0:
            session.scale_command("timer_start")
            session.write({"type": "k2_auto", "t": session.t(), "cmd": "timer_start", "why": why, "due": round(due, 1)})
    finally:
        session.on_weight.remove(on_weight)


async def watch_state(m: Machine, session: Session, gone: asyncio.Event, stop_at: float | None = None,
                      auto: dict | None = None) -> None:
    write, now, say = session.write, session.t, session.say
    last = {"state": None, "error": "ok", "at": time.monotonic(), "temp": None}
    pilot: asyncio.Task | None = None

    def on_reply(r: k.Reply) -> None:
        if r.cmd != k.GET_STATE or not r.fields:
            return
        last["at"] = time.monotonic()
        nonlocal pilot
        st, err = r.fields["state"], r.fields["error"]
        if st == "brewing" and last["state"] == "brewing" and r.fields["temp_c"] != last["temp"]:
            write({"type": "k2_temp", "t": now(), "temp_c": r.fields["temp_c"]})
        last["temp"] = r.fields["temp_c"]
        if st != last["state"] and st == "brewing" and auto and (pilot is None or pilot.done()):
            pilot = asyncio.create_task(autopilot(session, r.fields["temp_c"], auto, lambda: last["state"] == "brewing"))
        if st != last["state"]:
            write({"type": "k2", "t": now(), "state": st, "temp_c": r.fields["temp_c"]})
            say(f"K2 {st} {r.fields['temp_c']} C")
            last["state"] = st
            if stop and st == "brewing":
                stop.reset()
        if err != last["error"]:
            say(f"K2 ERROR: {err}" if err != "ok" else "K2 error cleared")
            last["error"] = err

    stop = StopAt(stop_at) if stop_at is not None else None
    stopping: asyncio.Task | None = None  # one per connection and shot

    def on_weight(t: float, g: float) -> None:
        nonlocal stopping
        if last["state"] == "brewing" and (stopping is None or stopping.done()) and stop.reached(t, g):
            stop.reset()  # needs a new zero reading before it may fire again
            stopping = asyncio.create_task(stop_pump(m, session, stop_at, g, lambda: last["state"] == "brewing"))

    m.on_reply = on_reply
    if k.GET_STATE in m.last:
        on_reply(m.last[k.GET_STATE])
    if stop:
        session.on_weight.append(on_weight)
    try:
        while not gone.is_set():
            try:
                await asyncio.wait_for(gone.wait(), POLL_S)
            except TimeoutError:
                if time.monotonic() - last["at"] > POLL_S:
                    await m.c.write_gatt_char(k.WRITE_UUID, k.frame(k.GET_STATE), response=False)
    finally:
        if stop:
            session.on_weight.remove(on_weight)
        if stopping:
            stopping.cancel()
        if pilot:
            pilot.cancel()


def settings_text(s: dict) -> str:
    out = f"{s['temp_c']} C, flow {s['flow']}, pre-infusion {s['soak']} s, pause {s['pause']} s"
    if "extraction" in s:
        out += f", extraction {s['extraction']} s"
    return out
