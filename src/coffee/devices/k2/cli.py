"""Commands of the iKape K2 / K2 Pro espresso machine.

  coffee machine status [-s 10]          settings and live state (read-only; also syncs the machine's clock)
  coffee machine set --temp 92 --flow 3 --soak 8 --pause 8 --extraction 40 --yes
                             change settings (only the ones given), then read them back
  coffee machine start brew|heat|extract --yes    brew = heat + pre-infusion + pause + extraction
  coffee machine stop                    stop whatever runs

The machine takes one BLE connection: close the phone app first.
Anything that heats, pumps or changes settings needs --yes: check water, holder and cup first.
"""
from __future__ import annotations

import argparse
import asyncio
import time
from datetime import datetime
from typing import Callable

from bleak import BleakClient, BleakScanner

from . import protocol as k

QUIET_S = 6.0  # the K2 Pro ignored everything when written to 1 s after notify-on, answered after 6 s of silence (2026-12-20)
GAP_S = 0.1


class Machine:
    def __init__(self, client: BleakClient):
        self.c = client
        self.dec = k.Decoder()
        self.last: dict[int, k.Reply] = {}
        self.events: dict[int, asyncio.Event] = {}
        self.on_reply = None
        self.t0 = time.monotonic()

    def _rx(self, _, data: bytearray) -> None:
        for r in self.dec.feed(bytes(data)):
            self.last[r.cmd] = r
            self.events.setdefault(r.cmd, asyncio.Event()).set()
            if self.on_reply:
                self.on_reply(r)

    async def start(self) -> None:
        await self.c.start_notify(k.NOTIFY_UUID, self._rx)
        await asyncio.sleep(QUIET_S)
        if not await self.ask(k.set_time(datetime.now()), k.SET_TIME, tries=4, timeout=2.5):
            raise RuntimeError("the machine does not answer (asleep, or the phone app connected)")

    async def ask(self, pkt: bytes, cmd: int, tries: int = 4, timeout: float = 1.5) -> k.Reply | None:
        """Send and wait for the reply with the same opcode; resend on silence."""
        for _ in range(tries):
            ev = self.events.setdefault(cmd, asyncio.Event())
            ev.clear()
            await self.c.write_gatt_char(k.WRITE_UUID, pkt, response=False)
            try:
                await asyncio.wait_for(ev.wait(), timeout)
                await asyncio.sleep(GAP_S)
                return self.last[cmd]
            except TimeoutError:
                pass
        return None

    async def settings(self) -> tuple[dict, dict]:
        t = await self.ask(k.frame(k.GET_TEMP), k.GET_TEMP)
        p = await self.ask(k.frame(k.GET_PARAMS), k.GET_PARAMS)
        if not t or not p:
            raise RuntimeError("no reply to the settings query")
        return t.fields, p.fields

    async def apply(self, want: dict, t: dict, p: dict) -> tuple[dict, dict, list[str]]:
        """Send the settings in `want` (keys temp, flow, soak, pause, extraction; None = keep), read
        them back. `t`, `p` are the current settings: unchanged fields are copied from them, ranges
        checked against them (ValueError before anything is sent). Returns new t, p and what the
        machine did not take."""
        want = {n: v for n, v in want.items() if v is not None}
        check(want, t, p)
        if "temp" in want:
            await self.c.write_gatt_char(k.WRITE_UUID, k.set_temp(want["temp"]), response=False)
            await asyncio.sleep(0.3)
        if want.keys() - {"temp"}:
            ext = want.get("extraction", p.get("extraction")) if "extraction" in p else None
            pkt = k.set_params(want.get("flow", p["flow"]), want.get("soak", p["soak"]),
                               want.get("pause", p["pause"]), ext)
            await self.c.write_gatt_char(k.WRITE_UUID, pkt, response=False)
            await asyncio.sleep(0.3)
        t2, p2 = await self.settings()
        got = {"temp": t2["preset_c"], **p2}
        return t2, p2, [f"{n} {v} -> {got.get(n)}" for n, v in want.items() if got.get(n) != v]


SETTINGS = ("temp", "flow", "soak", "pause", "extraction")


def check(want: dict, t: dict, p: dict) -> None:
    """Every value in `want` inside the range the machine reports; raises ValueError."""
    ranges = {"temp": (t["min_c"], t["max_c"]), "flow": p.get("flow_range", (0, 2)),
              "soak": p["soak_range"], "pause": p["pause_range"]}
    if "extraction" in p:
        ranges["extraction"] = p["extraction_range"]
    for n, v in want.items():
        if n not in ranges:
            raise ValueError(f"{n}: the machine has no such setting")
        lo, hi = ranges[n]
        if not lo <= v <= hi:
            raise ValueError(f"{n} {v} outside the machine's range {lo}-{hi}")
        if n == "extraction" and v % 10:
            raise ValueError(f"extraction {v}: the phone app moves it in steps of 10, keep to them")


def flat(t: dict, p: dict) -> dict:
    """Settings as one flat dict: temp_c, flow, soak, pause, extraction (if the machine has it)."""
    out = {"temp_c": t["preset_c"], "flow": p["flow"], "soak": p["soak"], "pause": p["pause"]}
    if "extraction" in p:
        out["extraction"] = p["extraction"]
    return out


def parse_settings(spec: str) -> dict:
    """"temp=92,flow=3,soak=8" -> {"temp": 92, ...}; names from SETTINGS."""
    out = {}
    for part in spec.replace(" ", ",").split(","):
        if not part:
            continue
        name, _, val = part.partition("=")
        if name not in SETTINGS or not val.lstrip("-").isdigit():
            raise ValueError(f"bad setting {part!r}: use {'=N,'.join(SETTINGS)}=N")
        out[name] = int(val)
    return out


def is_machine(d, a) -> bool:
    return (a.local_name or d.name or "").lower().startswith(k.NAME_PREFIX)


async def connect(timeout: float = 15.0) -> BleakClient:
    dev = await BleakScanner.find_device_by_filter(is_machine, timeout=timeout)
    if not dev:
        raise SystemExit("Machine not found: is it on and not connected to the phone?")
    return BleakClient(dev, timeout=20)


def show(t: dict, p: dict) -> None:
    print(f"temp {t['preset_c']} C (range {t['min_c']}-{t['max_c']})")
    line = f"flow {p['flow']}"
    if "flow_range" in p:
        line += f" (range {p['flow_range'][0]}-{p['flow_range'][1]})"
    line += f", pre-infusion {p['soak']} s, pause {p['pause']} s"
    if "extraction" in p:
        line += f", extraction {p['extraction']} s (includes pre-infusion and pause)"
    print(line)


async def status(seconds: float) -> None:
    async with await connect() as c:
        m = Machine(c)
        await m.start()
        show(*await m.settings())
        st = m.last.get(k.GET_STATE)
        if st:
            print("state", st)
        m.on_reply = lambda r: r.cmd == k.GET_STATE and print(f"{time.monotonic() - m.t0:6.1f} s  {r}")
        await asyncio.sleep(seconds)


async def set_(a: argparse.Namespace) -> None:
    async with await connect() as c:
        m = Machine(c)
        await m.start()
        t, p = await m.settings()
        print("before:")
        show(t, p)
        try:
            t2, p2, bad = await m.apply({n: getattr(a, n) for n in SETTINGS}, t, p)
        except ValueError as e:
            raise SystemExit(str(e))
        print("after:")
        show(t2, p2)
        print("NOT ACCEPTED: " + ", ".join(bad) if bad else "accepted")


async def work(mode: str | None) -> None:
    async with await connect() as c:
        m = Machine(c)
        await m.start()
        if mode is None:
            for md in (k.HEAT_EXTRACT, k.HEAT, k.EXTRACT):
                await m.ask(k.work_state(md, False), k.SET_WORK_STATE, tries=2)
            print("stop sent")
        else:
            show(*await m.settings())
            r = await m.ask(k.work_state(k.MODES[mode], True), k.SET_WORK_STATE)
            print("started" if r else "no acknowledgement")
        await asyncio.sleep(2)
        st = m.last.get(k.GET_STATE)
        if st:
            print("state", st)


def add_commands(ap: argparse.ArgumentParser) -> None:
    sub = ap.add_subparsers(dest="action", required=True, metavar="action")
    s = sub.add_parser("status", help="settings and live state (read-only)")
    s.add_argument("-s", "--seconds", type=float, default=5.0, help="how long to show the live state")
    s = sub.add_parser("set", help="change settings, then read them back")
    s.add_argument("--temp", type=int, help="°C")
    s.add_argument("--flow", type=int)
    s.add_argument("--soak", type=int, help="pre-infusion, s")
    s.add_argument("--pause", type=int, help="pause after pre-infusion, s")
    s.add_argument("--extraction", type=int, help="s, counts pre-infusion and pause too")
    s.add_argument("--yes", action="store_true")
    s = sub.add_parser("start", help="start heating / brewing")
    s.add_argument("mode", choices=list(k.MODES))
    s.add_argument("--yes", action="store_true")
    sub.add_parser("stop", help="stop whatever runs")


def run(a: argparse.Namespace, error: Callable[[str], None]) -> None:
    if a.action in ("set", "start") and not a.yes:
        error(f"{a.action} changes the machine: add --yes")
    if a.action == "status":
        asyncio.run(status(a.seconds))
    elif a.action == "set":
        asyncio.run(set_(a))
    elif a.action == "start":
        asyncio.run(work(a.mode))
    else:
        asyncio.run(work(None))
