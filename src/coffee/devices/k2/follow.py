"""Follow the K2 in a recording (`coffee record --machine`): settings, optional settings change, states.

Next to the scale the machine is optional: when it is asleep, gone or drops the link, the recording
goes on and this keeps looking for it. Alone (`--machine` without `--scale`) it records until Ctrl+C;
the viewer needs weight data, so it does not show such a file. Lines it writes:

  {"type": "k2_conn", "t": ..., "state": "connected" | "disconnected"}
  {"type": "k2_settings", "t": ..., "temp_c": 92, "flow": 3, "soak": 8, "pause": 8, "extraction": 40}
  {"type": "k2_set", "t": ..., "want": {...}, "accepted": true, "bad": []}
  {"type": "k2", "t": ..., "state": "brewing", "temp_c": 86}     on every state change only
  {"type": "k2_stop", "t": ..., "at": 18.0, "g": 18.2, "sent": 1, "ok": true}     --machine-stop-at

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


def record_opts(a: argparse.Namespace) -> dict:
    stop_at = a.machine_stop_at
    if stop_at is not None:
        if not 5 <= stop_at <= 100:
            raise ValueError("--machine-stop-at: use 5 to 100 g")
        if not a.scale:
            raise ValueError("--machine-stop-at needs --scale")
        if not a.yes:
            raise ValueError("--machine-stop-at stops the machine: add --yes")
    if a.machine_set is None:
        return {"want": None, "stop_at": stop_at}
    want = parse_settings(a.machine_set)
    if not want:
        raise ValueError("--machine-set is empty")
    if not a.yes:
        raise ValueError("--machine-set changes the machine: add --yes")
    return {"want": want, "stop_at": stop_at}


async def follow(session: Session, want: dict | None = None, stop_at: float | None = None) -> None:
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
                write({"type": "k2_settings", "t": now(), **flat(t, p)})
                say("K2 " + settings_text(flat(t, p)))
                if not applied:
                    applied = True  # once per recording, also if it fails
                    try:
                        t, p, bad = await m.apply(want, t, p)
                        write({"type": "k2_set", "t": now(), "want": want, "accepted": not bad, "bad": bad})
                        write({"type": "k2_settings", "t": now(), **flat(t, p)})
                        say(f"K2 set {'NOT ACCEPTED: ' + ', '.join(bad) if bad else 'accepted'}: "
                            + settings_text(flat(t, p)))
                    except ValueError as e:
                        write({"type": "k2_set", "t": now(), "want": want, "accepted": False, "bad": [str(e)]})
                        say(f"K2 set refused, nothing sent: {e}")
                await watch_state(m, session, gone, stop_at)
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


async def watch_state(m: Machine, session: Session, gone: asyncio.Event, stop_at: float | None = None) -> None:
    write, now, say = session.write, session.t, session.say
    last = {"state": None, "error": "ok", "at": time.monotonic()}

    def on_reply(r: k.Reply) -> None:
        if r.cmd != k.GET_STATE or not r.fields:
            return
        last["at"] = time.monotonic()
        st, err = r.fields["state"], r.fields["error"]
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


def settings_text(s: dict) -> str:
    out = f"{s['temp_c']} C, flow {s['flow']}, pre-infusion {s['soak']} s, pause {s['pause']} s"
    if "extraction" in s:
        out += f", extraction {s['extraction']} s"
    return out
