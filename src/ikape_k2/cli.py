"""Command-line client for the iKape K2 / K2 Pro espresso machine.

  k2 status [-s 10]          settings and live state (read-only; also syncs the machine's clock)
  k2 set --temp 92 --flow 3 --soak 8 --pause 8 --extraction 40 --yes
                             change settings (only the ones given), then read them back
  k2 start brew|heat|extract --yes    brew = heat + pre-infusion + pause + extraction
  k2 stop                    stop whatever runs

The machine takes one BLE connection: close the phone app first.
Anything that heats, pumps or changes settings needs --yes: check water, holder and cup first.
"""
from __future__ import annotations

import argparse
import asyncio
import time
from datetime import datetime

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
            raise RuntimeError("the machine does not answer (is the phone app connected?)")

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


async def connect(timeout: float = 15.0) -> BleakClient:
    dev = await BleakScanner.find_device_by_filter(
        lambda d, a: (a.local_name or d.name or "").lower().startswith(k.NAME_PREFIX), timeout=timeout
    )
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
        if a.temp is not None:
            lo, hi = t["min_c"], t["max_c"]
            if not lo <= a.temp <= hi:
                raise SystemExit(f"temp {a.temp} outside the machine's range {lo}-{hi}")
            await m.c.write_gatt_char(k.WRITE_UUID, k.set_temp(a.temp), response=False)
            await asyncio.sleep(0.3)
        if any(v is not None for v in (a.flow, a.soak, a.pause, a.extraction)):
            flow = p["flow"] if a.flow is None else a.flow
            soak = p["soak"] if a.soak is None else a.soak
            pause = p["pause"] if a.pause is None else a.pause
            ext = p.get("extraction") if a.extraction is None else a.extraction
            checks = [("flow", flow, p.get("flow_range", (0, 2))), ("pre-infusion", soak, p["soak_range"]),
                      ("pause", pause, p["pause_range"])]
            if "extraction" in p:
                checks.append(("extraction", ext, p["extraction_range"]))
            else:
                ext = None
            for name, v, (lo, hi) in checks:
                if not lo <= v <= hi:
                    raise SystemExit(f"{name} {v} outside the machine's range {lo}-{hi}")
            await m.c.write_gatt_char(k.WRITE_UUID, k.set_params(flow, soak, pause, ext), response=False)
            await asyncio.sleep(0.3)
        t2, p2 = await m.settings()
        print("after:")
        show(t2, p2)
        want = {"preset_c": a.temp, "flow": a.flow, "soak": a.soak, "pause": a.pause, "extraction": a.extraction}
        got = {**t2, **p2}
        bad = [f"{n} {v} -> {got.get(n)}" for n, v in want.items() if v is not None and got.get(n) != v]
        print("NOT ACCEPTED: " + ", ".join(bad) if bad else "accepted")


async def run(mode: str | None) -> None:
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


def main() -> None:
    ap = argparse.ArgumentParser(prog="k2", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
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
    a = ap.parse_args()
    if a.cmd in ("set", "start") and not a.yes:
        raise SystemExit(f"k2 {a.cmd} changes the machine: add --yes")
    if a.cmd == "status":
        asyncio.run(status(a.seconds))
    elif a.cmd == "set":
        asyncio.run(set_(a))
    elif a.cmd == "start":
        asyncio.run(run(a.mode))
    else:
        asyncio.run(run(None))


if __name__ == "__main__":
    main()
