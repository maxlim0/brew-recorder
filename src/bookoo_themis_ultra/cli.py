"""Command-line tools for the BOOKOO Themis Ultra scale.

  bookoo scan            find BOOKOO scales nearby
  bookoo probe [name]    dump GATT table and raw notifications (debugging)
  bookoo watch [name]    live weight / flow / timer
  bookoo record [label]  record a brewing session to recordings/*.jsonl
  bookoo plot [file]     brew viewer: weight and flow of every recording (HTML, opens in the browser)
  bookoo info            firmware version and serial
  bookoo tare            tare
  bookoo timer start|stop|reset|tare-start
  bookoo mode weight|timing|timing-auto|ratio|ratio-auto   (V4; add --v3 for old firmware)
  bookoo powder 18.5     set the dose in grams (V4)
  bookoo ready on|off    enter / leave ready in an automatic submode (V4.0.3+)
  bookoo autostop timing|ratio flow|filter|server   automatic stop condition (V4)
  bookoo keepawake       reset the auto power-off countdown (V4.0.1+)
  bookoo shutdown        power off (V4)
  bookoo beep 0-3        beep volume (0 = mute)
  bookoo autooff 5-30    auto power-off, minutes
  bookoo smoothing on|off  flow-rate smoothing
"""
from __future__ import annotations

import argparse
import asyncio
import time

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from . import protocol as p


def _is_bookoo(dev: BLEDevice, adv: AdvertisementData) -> bool:
    name = (adv.local_name or dev.name or "").lower()
    return "bookoo" in name or p.SERVICE_UUID in [u.lower() for u in adv.service_uuids]


def _hex(data: bytes) -> str:
    return " ".join(f"{b:02x}" for b in data)


async def find(target: str | None, timeout: float = 15.0) -> BLEDevice | None:
    if target:
        dev = await BleakScanner.find_device_by_address(target, timeout=timeout)
        if dev:
            return dev
        t = target.lower()
        return await BleakScanner.find_device_by_filter(
            lambda d, a: t in (a.local_name or d.name or "").lower(), timeout=timeout
        )
    return await BleakScanner.find_device_by_filter(_is_bookoo, timeout=timeout)


async def scan(timeout: float, all_devices: bool) -> None:
    print(f"Scanning {timeout:.0f}s...")
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    rows = sorted(found.values(), key=lambda x: x[1].rssi, reverse=True)
    shown = 0
    for dev, adv in rows:
        hit = _is_bookoo(dev, adv)
        if not (hit or all_devices):
            continue
        shown += 1
        mark = "*" if hit else " "
        print(f"{mark} {adv.rssi:>4} dBm  {dev.address}  {adv.local_name or dev.name or '-'!r}")
        print(f"         services: {', '.join(adv.service_uuids) or '-'}")
    if not shown:
        print("No BOOKOO scale found. Is it on and not connected to the phone app?")
        print("Use --all to list every BLE device.")


async def probe(target: str | None, seconds: float) -> None:
    dev = await find(target)
    if not dev:
        print("Device not found.")
        return
    print(f"Connecting to {dev.name!r} {dev.address} ...")
    async with BleakClient(dev) as client:
        notify = []
        for svc in client.services:
            print(f"SERVICE {svc.uuid}  ({svc.description})")
            for ch in svc.characteristics:
                print(f"  CHAR {ch.uuid}  [{','.join(ch.properties)}]")
                if "read" in ch.properties:
                    try:
                        val = await client.read_gatt_char(ch)
                        print(f"       read: {_hex(val)}  {bytes(val)!r}")
                    except Exception as e:
                        print(f"       read error: {e}")
                if {"notify", "indicate"} & set(ch.properties):
                    notify.append(ch)
        t0 = time.monotonic()
        for ch in notify:
            def h(_, data: bytearray, u=ch.uuid[4:8]):
                print(f"{time.monotonic() - t0:7.2f}s  {u}  [{len(data):>2}] {_hex(data)}", flush=True)
            try:
                await client.start_notify(ch, h)
            except Exception as e:
                print(f"subscribe failed {ch.uuid}: {e}")
        print(f"\nListening {seconds:.0f}s...\n")
        await asyncio.sleep(seconds)


async def watch(target: str | None, seconds: float) -> None:
    dev = await find(target)
    if not dev:
        print("BOOKOO scale not found.")
        return
    print(f"Connecting to {dev.name!r} {dev.address} ...")
    async with BleakClient(dev) as client:
        print("Connected.")

        def on_data(_, data: bytearray):
            pkt = bytes(data)
            msg = p.parse(pkt)
            if isinstance(msg, p.Weight):
                print(
                    f"\r{msg.ms / 1000:7.2f}s  {msg.grams:8.2f} {msg.unit}  "
                    f"{msg.flow:7.2f} g/s  bat {msg.battery:3d}%   ",
                    end="", flush=True,
                )
            elif isinstance(msg, p.Firmware):
                print(f"\nFirmware: {msg}")
            elif msg is not None:
                print(f"\n{msg}")
            else:
                ok = "ok" if p.valid(pkt) else "BAD CHECKSUM"
                print(f"\nraw [{len(pkt)}] {_hex(pkt)}  ({ok})")

        await client.start_notify(p.WEIGHT_CHAR_UUID, on_data)
        await client.start_notify(p.COMMAND_CHAR_UUID, on_data)
        await client.write_gatt_char(p.COMMAND_CHAR_UUID, p.command(p.CMD_FIRMWARE_VERSION), response=True)
        print(f"Watching {seconds:.0f}s. Ctrl+C to quit.\n")
        await asyncio.sleep(seconds)
        print()


async def send(target: str | None, packets: list[bytes], wait_reply: bool = False) -> None:
    """Send commands and print whatever the scale answers (weight packets skipped).

    Replies come on both characteristics: firmware 0C, auto event 0D and mode 0E on
    0xFF12, powder 0F on 0xFF11 (observed on V4.0.5).

    wait_reply: wait (up to 5 s) for at least one reply, e.g. the firmware version.
    Otherwise just listen 1 s for confirmations (mode 0E, powder 0F, auto event 0D).
    """
    dev = await find(target)
    if not dev:
        print("BOOKOO scale not found.")
        return
    async with BleakClient(dev) as client:
        got = asyncio.Event()

        def on_reply(_, data: bytearray):
            msg = p.parse(bytes(data))
            if isinstance(msg, p.Weight):
                return
            if isinstance(msg, p.Firmware):
                print(f"Firmware: {msg}")
            elif msg is not None:
                print(msg)
            else:
                print(f"reply: {_hex(data)}")
            got.set()

        await client.start_notify(p.COMMAND_CHAR_UUID, on_reply)
        await client.start_notify(p.WEIGHT_CHAR_UUID, on_reply)
        for pkt in packets:
            # The scale ignores writes without response (verified on V3.1.0 and V4.0.5).
            await client.write_gatt_char(p.COMMAND_CHAR_UUID, pkt, response=True)
            print(f"sent {_hex(pkt)}")
        if wait_reply:
            try:
                await asyncio.wait_for(got.wait(), 5)
            except TimeoutError:
                print("no reply")
        else:
            await asyncio.sleep(1)


TIMER = {
    "start": p.CMD_TIMER_START,
    "stop": p.CMD_TIMER_STOP,
    "reset": p.CMD_TIMER_RESET,
    "tare-start": p.CMD_TARE_AND_START,
}


def _range(lo: int, hi: int):
    def conv(v: str) -> int:
        n = int(v)
        if not lo <= n <= hi:
            raise argparse.ArgumentTypeError(f"must be {lo}-{hi}")
        return n
    return conv


def _offsets(v: str) -> list[float]:
    """"25,55,1:30" -> [25.0, 55.0, 90.0]; m:ss allowed."""
    out = []
    for x in filter(None, (s.strip() for s in v.split(","))):
        try:
            m, _, sec = x.rpartition(":")
            out.append(int(m or 0) * 60 + float(sec))
        except ValueError:
            raise argparse.ArgumentTypeError(f"bad offset {x!r}: use seconds or m:ss")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(prog="bookoo", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="find BOOKOO scales")
    s.add_argument("-t", "--timeout", type=float, default=10.0)
    s.add_argument("--all", action="store_true", help="show every BLE device")
    for name, h in (("probe", "dump GATT + raw notifications"), ("watch", "live weight")):
        x = sub.add_parser(name, help=h)
        x.add_argument("target", nargs="?", help="address or part of the name (default: first BOOKOO)")
        x.add_argument("-s", "--seconds", type=float, default=60.0)
    target_help = "address or part of the name (default: first BOOKOO)"
    pl = sub.add_parser("plot", help="brew viewer: weight, flow, labelled events of every recording (HTML)")
    pl.add_argument("file", nargs="?", help="recording .jsonl (default: the newest in recordings/)")
    pl.add_argument("-o", "--out", help="output .html (default: a temp folder)")
    pl.add_argument("--no-open", action="store_true", help="do not open the browser")
    r = sub.add_parser("record", help="record a brewing session (JSONL)")
    r.add_argument("label", nargs="?", default="session", help="e.g. v60, espresso, dzhezva")
    r.add_argument("-o", "--out", default="recordings", help="output directory")
    r.add_argument("--autooff", type=_range(5, 30), default=30, help="auto-off minutes during recording")
    r.add_argument("--target", help=target_help)
    r.add_argument("--no-plot", action="store_true", help="do not open the brew viewer after the stop")
    r.add_argument("--beeps", type=_offsets, default=[],
                   help="pour signals: seconds on the scale timer, e.g. 25,55,90 (one beep each)")
    r.add_argument("--reconnect-grace", type=float, default=10.0,
                   help="after a disconnect, stop if the scale is not back in this many seconds (0 = never stop)")
    r.add_argument("--k2", action="store_true",
                   help="also follow the iKape K2 espresso machine: settings and state into the same file (read-only)")
    r.add_argument("--k2-set", metavar="temp=92,flow=3,...",
                   help="change machine settings once at its first connection (temp, flow, soak, pause, extraction); "
                        "needs --yes, implies --k2")
    r.add_argument("--yes", action="store_true", help="owner's yes for --k2-set")
    cmds = {
        "info": ("firmware version and serial", None),
        "tare": ("tare", None),
        "timer": ("timer control", {"choices": list(TIMER)}),
        "mode": ("switch mode", {"choices": list(dict.fromkeys([*p.MODES_V4, *p.MODES_V3]))}),
        "powder": ("set the dose, grams (V4)", {"type": float}),
        "ready": ("enter/leave ready in an automatic submode (V4.0.3+)", {"choices": ["on", "off"]}),
        "keepawake": ("reset the auto power-off countdown (V4.0.1+)", None),
        "shutdown": ("power off (V4)", None),
        "beep": ("beep volume 0-3, 0 = mute", {"type": _range(0, 3)}),
        "autooff": ("auto power-off, 5-30 minutes", {"type": _range(5, 30)}),
        "smoothing": ("flow-rate smoothing", {"choices": ["on", "off"]}),
    }
    for name, (h, arg) in cmds.items():
        x = sub.add_parser(name, help=h)
        if arg:
            x.add_argument("value", **arg)
        x.add_argument("--target", help=target_help)
        if name == "mode":
            x.add_argument("--v3", action="store_true", help="use the firmware V3.x format")
    x = sub.add_parser("autostop", help="automatic stop condition per mode (V4)")
    x.add_argument("mode", choices=list(p.AUTO_STOP_MODES))
    x.add_argument("condition", choices=list(p.AUTO_STOP_CONDITIONS),
                   help="flow = liquid stops, filter / server = removed from the scale")
    x.add_argument("--target", help=target_help)
    a = ap.parse_args()
    if a.cmd == "mode":
        table = p.MODES_V3 if a.v3 else p.MODES_V4
        if a.value not in table:
            ap.error(f"mode {a.value!r} needs {'--v3' if a.value == 'auto' else 'firmware V4 (drop --v3)'}")
    k2_set = None
    if a.cmd == "record" and a.k2_set:
        from ikape_k2.cli import parse_settings
        try:
            k2_set = parse_settings(a.k2_set)
        except ValueError as e:
            ap.error(str(e))
        if not a.yes:
            ap.error("--k2-set changes the machine: add --yes")
    if a.cmd == "powder" and not 0.1 <= a.value <= 999.9:
        ap.error("powder must be 0.1-999.9 g")
    try:
        if a.cmd == "scan":
            asyncio.run(scan(a.timeout, a.all))
        elif a.cmd == "probe":
            asyncio.run(probe(a.target, a.seconds))
        elif a.cmd == "watch":
            asyncio.run(watch(a.target, a.seconds))
        elif a.cmd == "record":
            from pathlib import Path
            from .record import record
            asyncio.run(record(a.label, Path(a.out), a.target, a.autooff, show_plot=not a.no_plot,
                               beeps=a.beeps, reconnect_grace=a.reconnect_grace,
                               k2=a.k2 or bool(k2_set), k2_set=k2_set))
        elif a.cmd == "plot":
            from pathlib import Path
            from .plot import plot
            plot(Path(a.file) if a.file else None, Path(a.out) if a.out else None, not a.no_open)
        elif a.cmd == "info":
            asyncio.run(send(a.target, [p.command(p.CMD_FIRMWARE_VERSION)], wait_reply=True))
        else:
            pkt = {
                "tare": lambda: p.command(p.CMD_TARE),
                "timer": lambda: p.command(TIMER[a.value]),
                "mode": lambda: p.command(p.CMD_SET_MODE, *(p.MODES_V3 if a.v3 else p.MODES_V4)[a.value]),
                "powder": lambda: p.powder_command(a.value),
                "ready": lambda: p.command(p.CMD_READY, 0 if a.value == "on" else 1),
                "keepawake": lambda: p.command(p.CMD_KEEP_AWAKE),
                "shutdown": lambda: p.command(p.CMD_SHUTDOWN),
                "autostop": lambda: p.command(p.CMD_AUTO_STOP, p.AUTO_STOP_MODES[a.mode],
                                              p.AUTO_STOP_CONDITIONS[a.condition]),
                "beep": lambda: p.command(p.CMD_BEEP, 0, a.value),
                "autooff": lambda: p.command(p.CMD_AUTO_OFF, 0, a.value),
                "smoothing": lambda: p.command(p.CMD_FLOW_SMOOTHING, a.value == "on"),
            }[a.cmd]()
            asyncio.run(send(a.target, [pkt]))
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
