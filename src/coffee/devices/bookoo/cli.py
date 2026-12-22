"""Commands of the BOOKOO Themis Ultra scale.

  coffee scale watch [name]    live weight / flow / timer
  coffee scale probe [name]    dump GATT table and raw notifications (debugging)
  coffee scale info            firmware version and serial
  coffee scale tare            tare
  coffee scale timer start|stop|reset|tare-start
  coffee scale mode weight|timing|timing-auto|ratio|ratio-auto   (V4; add --v3 for old firmware)
  coffee scale powder 18.5     set the dose in grams (V4)
  coffee scale ready on|off    enter / leave ready in an automatic submode (V4.0.3+)
  coffee scale autostop timing|ratio flow|filter|server   automatic stop condition (V4)
  coffee scale keepawake       reset the auto power-off countdown (V4.0.1+)
  coffee scale shutdown        power off (V4)
  coffee scale beep 0-3        beep volume (0 = mute)
  coffee scale autooff 5-30    auto power-off, minutes
  coffee scale smoothing on|off  flow-rate smoothing

The scale takes one BLE connection: close the phone app first.
"""
from __future__ import annotations

import argparse
import asyncio
import time
from typing import Callable

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from . import protocol as p


def is_scale(dev: BLEDevice, adv: AdvertisementData) -> bool:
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
    return await BleakScanner.find_device_by_filter(is_scale, timeout=timeout)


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


def int_range(lo: int, hi: int):
    def conv(v: str) -> int:
        n = int(v)
        if not lo <= n <= hi:
            raise argparse.ArgumentTypeError(f"must be {lo}-{hi}")
        return n
    return conv


def add_commands(ap: argparse.ArgumentParser) -> None:
    sub = ap.add_subparsers(dest="action", required=True, metavar="action")
    target_help = "address or part of the name (default: first BOOKOO)"
    for name, h in (("watch", "live weight"), ("probe", "dump GATT + raw notifications")):
        x = sub.add_parser(name, help=h)
        x.add_argument("target", nargs="?", help=target_help)
        x.add_argument("-s", "--seconds", type=float, default=60.0)
    cmds = {
        "info": ("firmware version and serial", None),
        "tare": ("tare", None),
        "timer": ("timer control", {"choices": list(TIMER)}),
        "mode": ("switch mode", {"choices": list(dict.fromkeys([*p.MODES_V4, *p.MODES_V3]))}),
        "powder": ("set the dose, grams (V4)", {"type": float}),
        "ready": ("enter/leave ready in an automatic submode (V4.0.3+)", {"choices": ["on", "off"]}),
        "keepawake": ("reset the auto power-off countdown (V4.0.1+)", None),
        "shutdown": ("power off (V4)", None),
        "beep": ("beep volume 0-3, 0 = mute", {"type": int_range(0, 3)}),
        "autooff": ("auto power-off, 5-30 minutes", {"type": int_range(5, 30)}),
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


def run(a: argparse.Namespace, error: Callable[[str], None]) -> None:
    if a.action == "mode":
        table = p.MODES_V3 if a.v3 else p.MODES_V4
        if a.value not in table:
            error(f"mode {a.value!r} needs {'--v3' if a.value == 'auto' else 'firmware V4 (drop --v3)'}")
    if a.action == "powder" and not 0.1 <= a.value <= 999.9:
        error("powder must be 0.1-999.9 g")
    if a.action == "watch":
        asyncio.run(watch(a.target, a.seconds))
    elif a.action == "probe":
        asyncio.run(probe(a.target, a.seconds))
    elif a.action == "info":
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
        }[a.action]()
        asyncio.run(send(a.target, [pkt]))
