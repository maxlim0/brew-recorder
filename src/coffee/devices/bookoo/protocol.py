"""BOOKOO Themis Ultra BLE protocol.

Spec: https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md
"""
from __future__ import annotations

from dataclasses import dataclass


def uuid16(short: int) -> str:
    return f"0000{short:04x}-0000-1000-8000-00805f9b34fb"


SERVICE_UUID = uuid16(0x0FFE)
WEIGHT_CHAR_UUID = uuid16(0xFF11)  # notify
COMMAND_CHAR_UUID = uuid16(0xFF12)  # write (with response!) + notify for replies
# Verified on firmware V3.1.0 and V4.0.5: commands are ignored unless written with
# response, and replies (firmware, mode, powder, auto events) arrive as
# notifications on 0xFF12, not 0xFF11.

PRODUCT = 0x03
TYPE_COMMAND = 0x0A
TYPE_WEIGHT = 0x0B
TYPE_FIRMWARE = 0x0C
TYPE_AUTO_EVENT = 0x0D
TYPE_MODE = 0x0E  # undocumented, observed on V4.0.5: sent after every mode switch
TYPE_POWDER = 0x0F

# Command codes (DATA1 of a 0x0A packet)
CMD_TARE = 0x01
CMD_BEEP = 0x02
CMD_AUTO_OFF = 0x03
CMD_TIMER_START = 0x04
CMD_TIMER_STOP = 0x05
CMD_TIMER_RESET = 0x06
CMD_TARE_AND_START = 0x07
CMD_FLOW_SMOOTHING = 0x08
CMD_CALIBRATE = 0x09
CMD_FIRMWARE_VERSION = 0x0A
CMD_AUTO_STOP = 0x0B
CMD_SET_MODE = 0x0C
CMD_POWDER = 0x0D  # firmware >= V4.0.0
CMD_SHUTDOWN = 0x15  # firmware >= V4.0.0
CMD_READY = 0x18  # firmware >= V4.0.3, automatic submodes only
CMD_KEEP_AWAKE = 0x25  # firmware >= V4.0.1

MODE_NAMES = {0x00: "weight", 0x01: "timing", 0x02: "ratio", 0x03: "auto"}
SUBMODE_NAMES = {0x01: "manual", 0x02: "auto"}

# CMD_SET_MODE arguments (BYTE4, BYTE5).
# Release V3.0.4-V3.1.2: BYTE4 = mode, BYTE5 = 00; "auto" is a separate mode.
MODES_V3 = {"weight": (0x00, 0), "timing": (0x01, 0), "ratio": (0x02, 0), "auto": (0x03, 0)}
# Release V4.x: timing and ratio each have a manual (01) or automatic (02) submode.
MODES_V4 = {
    "weight": (0x00, 0x00),
    "timing": (0x01, 0x01),
    "timing-auto": (0x01, 0x02),
    "ratio": (0x02, 0x01),
    "ratio-auto": (0x02, 0x02),
}

# CMD_AUTO_STOP (V4 format): BYTE4 = target mode, BYTE5 = stop condition.
AUTO_STOP_MODES = {"timing": 0x01, "ratio": 0x02}
AUTO_STOP_CONDITIONS = {"flow": 0x00, "filter": 0x01, "server": 0x02}

AUTO_EVENTS = {0x00: "stopped", 0x01: "started", 0x02: "ready", 0x03: "exit-ready", 0x04: "exit-done"}


def powder_command(grams: float) -> bytes:
    """Set the dose (powder weight), 0.1-999.9 g, firmware >= V4.0.0."""
    v = round(grams * 10)
    if not 1 <= v <= 9999:
        raise ValueError("powder weight must be 0.1-999.9 g")
    return command(CMD_POWDER, v >> 8, v & 0xFF)


def checksum(data: bytes) -> int:
    x = 0
    for b in data:
        x ^= b
    return x


def command(code: int, d2: int = 0, d3: int = 0) -> bytes:
    body = bytes([PRODUCT, TYPE_COMMAND, code, d2, d3])
    return body + bytes([checksum(body)])


def _u24(b: bytes) -> int:
    return int.from_bytes(b[:3], "big")


def _sign(b: int) -> int:
    # ASCII '+' (0x2B) / '-' (0x2D), verified on hardware.
    return -1 if b == 0x2D else 1


@dataclass
class Weight:
    ms: int
    unit: str
    grams: float
    flow: float  # g/s
    battery: int
    standby_min: float
    beep: int
    smoothing: bool


@dataclass
class Firmware:
    version: int  # e.g. 0x0136 = 310 -> V3.1.0
    serial: str  # undocumented: ASCII in bytes 5-18, e.g. "SN2500xxxxxxxx" (identifies the unit: never log or publish it)

    def __str__(self) -> str:
        v = str(self.version)
        return f"V{'.'.join(v)} (raw 0x{self.version:04x}), serial {self.serial or '-'}"


@dataclass
class ModeState:
    """Undocumented type 0x0E, observed on V4.0.5 after each mode switch.

    03 0E <mode> <enabled-mask> <timing submode> <ratio submode> 00... <xor>
    e.g. timing auto: 03 0e 01 07 02 01 ...  (mask 07 = weight|timing|ratio enabled)
    """
    mode: int
    enabled: int
    timing: int
    ratio: int

    def __str__(self) -> str:
        m = MODE_NAMES.get(self.mode, f"?{self.mode:02x}")
        sub = {1: self.timing, 2: self.ratio}.get(self.mode)
        if sub is not None:
            m += f" ({SUBMODE_NAMES.get(sub, f'?{sub:02x}')})"
        return f"mode {m}; timing {SUBMODE_NAMES.get(self.timing, '?')}, ratio {SUBMODE_NAMES.get(self.ratio, '?')}, enabled 0x{self.enabled:02x}"


@dataclass
class Powder:
    grams: float

    def __str__(self) -> str:
        return f"powder {self.grams:.2f} g"


@dataclass
class AutoEvent:
    state: int
    ms: int
    grams: float
    result: float  # average flow (timing) or ratio (ratio mode)

    @property
    def name(self) -> str:
        return AUTO_EVENTS.get(self.state, f"?{self.state:02x}")

    def __str__(self) -> str:
        return f"auto {self.name}: {self.ms / 1000:.2f}s {self.grams:.2f} g result {self.result:.2f}"


def valid(pkt: bytes) -> bool:
    return len(pkt) >= 3 and checksum(pkt[:-1]) == pkt[-1]


def parse(pkt: bytes) -> Weight | Firmware | ModeState | Powder | AutoEvent | None:
    if len(pkt) < 20 or pkt[0] != PRODUCT or not valid(pkt):
        return None
    t = pkt[1]
    if t == TYPE_WEIGHT:
        return Weight(
            ms=_u24(pkt[2:5]),
            unit={1: "g", 2: "oz"}.get(pkt[5], f"?{pkt[5]:02x}"),
            grams=_sign(pkt[6]) * _u24(pkt[7:10]) / 100,
            flow=_sign(pkt[10]) * int.from_bytes(pkt[11:13], "big") / 100,
            battery=pkt[13],
            standby_min=int.from_bytes(pkt[14:16], "big") / 10,
            beep=pkt[16],
            smoothing=bool(pkt[17]),
        )
    if t == TYPE_FIRMWARE:
        serial = pkt[4:19].split(b"\0")[0].decode("ascii", "replace")
        return Firmware(version=int.from_bytes(pkt[2:4], "big"), serial=serial)
    if t == TYPE_MODE:
        return ModeState(mode=pkt[2], enabled=pkt[3], timing=pkt[4], ratio=pkt[5])
    if t == TYPE_POWDER:
        return Powder(grams=_sign(pkt[2]) * _u24(pkt[3:6]) / 100)
    if t == TYPE_AUTO_EVENT:
        return AutoEvent(
            state=pkt[2],
            ms=_u24(pkt[3:6]),
            grams=_sign(pkt[6]) * _u24(pkt[7:10]) / 100,
            result=_sign(pkt[10]) * int.from_bytes(pkt[11:13], "big") / 100,
        )
    return None
