"""iKape K2 / CERA+ PCM machine BLE protocol: frames, commands, reply decoding.

Written from SproControl's recovered protocol (MIT, unchanged copies in docs/ikape-k2/sprocontrol-*):
upstream verified it on an iKape K2. On our K2 Pro the clock, status and work-parameter replies were
seen and decoded on 2026-12-20 (flow range 1-15), the temperature reply and the 4-byte SET_PARAMS on
2026-12-21; it answers after its button wakes it. stop was verified on 2026-12-23; SET_TEMP with a new value and start are untested (docs/ikape-k2/README.md).

Frame to the machine, written to FFF2 without response:
    7F LEN_HI LEN_LO CHK CMD DATA...    LEN = len(DATA) + 5, CHK = sum of all other bytes & 0xFF
Replies on FFF1 notifications: same layout with header 7E; the top two bits of LEN_HI are a
fragment status. A notification may carry two frames or half of one: use Decoder.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


def uuid16(short: int) -> str:
    return f"0000{short:04x}-0000-1000-8000-00805f9b34fb"


SERVICE_UUID = uuid16(0xFFF0)
NOTIFY_UUID = uuid16(0xFFF1)
WRITE_UUID = uuid16(0xFFF2)  # write without response only
NAME_PREFIX = "hi-t-"  # advertised as "Hi-t-1292G0_xxxx"

GET_STATE = 0x00
SET_WORK_STATE = 0x02
SET_TIME = 0x04
GET_CUPS = 0x06
GET_INFO = 0x08
GET_TEMP = 0x15
SET_TEMP = 0x16
GET_PARAMS = 0x17
SET_PARAMS = 0x18
GET_TODAY_CUPS = 0x19
RESET = 0x20
SET_APPOINTMENT = 0x23
GET_APPOINTMENT = 0x24

# Opcodes that change nothing on the machine (SET_TIME only syncs its clock, the app does it on every
# connect). Everything else heats, pumps or changes settings and needs an explicit decision.
READ_ONLY = {GET_STATE, SET_TIME, GET_INFO, GET_TEMP, GET_PARAMS, GET_TODAY_CUPS, GET_APPOINTMENT}

# SET_WORK_STATE modes
HEAT = 0  # heat the water only
HEAT_EXTRACT = 1  # heat, then pre-infusion, pause, extraction
EXTRACT = 2  # pump without heating
MODES = {"heat": HEAT, "brew": HEAT_EXTRACT, "extract": EXTRACT}

STATES = ["standby", "brewing", "brew done", "extracting cold", "cold done", "heating", "heat done"]
ERRORS = ["ok", "dry burning", "battery overheating", "heater short circuit", "low battery hot", "low battery"]


def frame(cmd: int, data: bytes = b"") -> bytes:
    n = len(data) + 5
    head = bytes((0x7F, n >> 8 & 0xFF, n & 0xFF))
    return head + bytes(((sum(head) + cmd + sum(data)) & 0xFF, cmd)) + data


def set_time(now: datetime) -> bytes:
    """Clock sync, local time: [weekday Mon=1..Sun=7, month, day, year-2020, h, m, s]. Send first."""
    t = (now.isoweekday(), now.month, now.day, now.year - 2020, now.hour, now.minute, now.second)
    return frame(SET_TIME, bytes(v & 0xFF for v in t))


def c2f(c: float) -> int:
    return round(c * 1.8 + 32)


def f2c(f: float) -> int:
    return round((f - 32) / 1.8)


def set_temp(temp_c: int) -> bytes:
    """Preset temperature. Sent in °F; the machine stores whole °C and reads back floor(°C*1.8+32)."""
    return frame(SET_TEMP, bytes((c2f(temp_c) & 0xFF,)))


def set_params(flow: int, soak_s: int, pause_s: int, extraction_s: int | None) -> bytes:
    """Flow, pre-infusion, pause (standstill), extraction. Extraction counts the pre-infusion and the
    pause too. Send the 3-byte form (extraction None) only if GET_PARAMS had no extraction field."""
    vals = (flow, soak_s, pause_s) + (() if extraction_s is None else (extraction_s,))
    return frame(SET_PARAMS, bytes(v & 0xFF for v in vals))


def work_state(mode: int, start: bool) -> bytes:
    return frame(SET_WORK_STATE, bytes((mode & 0xFF, int(start))))


def handshake(now: datetime) -> list[bytes]:
    """The vendor app's connect sequence, minus GET_CUPS (keeps the cup counter untouched either way,
    but its reply is long and undecoded). Wait >= 300 ms after notify-on, 40 ms between writes."""
    return [set_time(now), frame(GET_TEMP), frame(GET_PARAMS), frame(GET_APPOINTMENT), frame(GET_INFO), frame(GET_STATE)]


@dataclass
class Reply:
    cmd: int
    data: bytes
    fragment: int  # 0 single, 1 first, 2 middle, 3 last
    fields: dict = field(default_factory=dict)

    def __str__(self) -> str:
        if self.fields:
            return f"{self.cmd:#04x} " + " ".join(f"{k}={v}" for k, v in self.fields.items())
        return f"{self.cmd:#04x} frag={self.fragment} data={self.data.hex(' ')}"


def decode_frame(f: bytes) -> Reply:
    cmd, d = f[4], f[5:]
    r = Reply(cmd=cmd, data=bytes(d), fragment=f[1] >> 6)
    if cmd == GET_STATE and len(d) >= 6:
        r.fields = dict(
            battery=d[1] & 0x7F,
            charging=bool(d[2] & 0x80),
            temp_c=d[3],
            state=STATES[d[4]] if d[4] < len(STATES) else d[4],
            error=ERRORS[d[5]] if d[5] < len(ERRORS) else d[5],
            b0=d[0],
        )
    elif cmd == GET_TEMP and len(d) >= 3:
        r.fields = dict(preset_c=f2c(d[2]), min_c=f2c(d[0]), max_c=f2c(d[1]), raw_f=list(d[:3]))
    elif cmd == GET_PARAMS and len(d) >= 7:
        r.fields = dict(flow=d[0], soak=d[1], soak_range=(d[2], d[3]), pause=d[4], pause_range=(d[5], d[6]))
        if len(d) > 9:
            r.fields.update(extraction=d[7], extraction_range=(d[8], d[9]))
        if len(d) > 11:
            r.fields.update(flow_range=(d[10], d[11]))
    return r


class Decoder:
    """Reassembles machine -> phone frames from notifications; bad checksums are dropped, and the
    decoder resyncs on the next header (a drowsy machine sends replies cut short)."""

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[Reply]:
        self.buf += data
        out = []
        while True:
            while self.buf and self.buf[0] != 0x7E:
                del self.buf[0]
            if len(self.buf) < 3:
                return out
            n = (self.buf[1] & 0x3F) << 8 | self.buf[2]
            if n < 5 or n >= 4096:
                del self.buf[0]
                continue
            if len(self.buf) < n:
                return out
            f = bytes(self.buf[:n])
            if (sum(f) - f[3]) & 0xFF == f[3]:
                del self.buf[:n]
                out.append(decode_frame(f))
            else:  # a cut frame swallowed the start of the next one: resync after its header
                del self.buf[0]


if __name__ == "__main__":  # self-check against upstream test vectors and live K2 replies
    assert frame(GET_STATE) == bytes.fromhex("7F 00 05 84 00")
    assert work_state(HEAT_EXTRACT, True) == bytes.fromhex("7F 00 07 8A 02 01 01")
    assert work_state(HEAT, False) == bytes.fromhex("7F 00 07 88 02 00 00")
    assert set_temp(92) == bytes.fromhex("7F 00 06 61 16 C6")
    assert set_params(1, 5, 3, 30) == bytes.fromhex("7F 00 09 C7 18 01 05 03 1E")
    assert set_params(1, 5, 3, None) == bytes.fromhex("7F 00 08 A8 18 01 05 03")
    assert set_time(datetime(2026, 10, 13, 14, 30, 5)) == bytes.fromhex("7F 00 0C DF 04 02 0A 0D 06 0E 1E 05")
    live = bytes.fromhex("7E 00 0B 02 00 01 45 02 31 00 00" "7E 00 08 96 15 64 CC CB" "7E 00 0F DA 17 02 07 00 0A 07 00 0A FA 1E FA")
    dec = Decoder()
    got = dec.feed(live[:7]) + dec.feed(live[7:20]) + dec.feed(live[20:])  # split across notifications
    assert [r.cmd for r in got] == [0x00, 0x15, 0x17], got
    assert (got[0].fields["battery"], got[0].fields["temp_c"], got[0].fields["state"]) == (69, 49, "standby")
    assert got[1].fields["preset_c"] == 95
    assert got[2].fields["extraction"] == 250 and got[2].fields["soak_range"] == (0, 10)
    assert Decoder().feed(bytes.fromhex("7E 00 0B 03 00 01 45 02 31 00 00")) == []  # bad checksum
    # drowsy machine (2026-12-21 18:10): replies cut to 8 bytes; the next whole frame must still decode
    cut = bytes.fromhex("7E 00 11 1D 17 03 08 00") + bytes.fromhex("7E 00 0B 02 00 01 45 02 31 00 00")
    assert [r.cmd for r in Decoder().feed(cut)] == [0x00]
    print("ok")
