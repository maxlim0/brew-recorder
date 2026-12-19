"""Extract a Nordic DFU image from an Android btsnoop_hci.log captured during an OTA update.

Collects every ATT Write (request/command) the phone sent, groups the payload by
(connection, attribute handle) and writes the concatenated bytes per handle.
The DFU packet characteristic is the handle with by far the most bytes; it holds
the init packet (.dat) followed by the firmware (.bin), possibly with retries.

Usage:
    python tools/btsnoop_dfu_extract.py btsnoop_hci.log OUT_DIR [firmware.zip]
With firmware.zip it checks that its .dat and .bin appear byte-for-byte in the capture.
"""
from __future__ import annotations

import collections
import hashlib
import struct
import sys
import zipfile
from pathlib import Path

ATT_CID = 0x0004
ATT_WRITE_REQ = 0x12
ATT_WRITE_CMD = 0x52


def records(data: bytes):
    if data[:8] != b"btsnoop\0":
        raise SystemExit("not a btsnoop file")
    pos = 16
    while pos + 24 <= len(data):
        _orig, incl, flags, _drops, _ts = struct.unpack(">IIIIq", data[pos:pos + 24])
        pos += 24
        yield flags, data[pos:pos + incl]
        pos += incl


def att_writes(data: bytes):
    """Yield (conn_handle, att_handle, value) for host->controller ATT writes."""
    partial: dict[int, bytearray] = {}
    need: dict[int, int] = {}
    for flags, pkt in records(data):
        if flags & 1 or not pkt or pkt[0] != 0x02:  # received, or not an H4 ACL packet
            continue
        hf, _alen = struct.unpack("<HH", pkt[1:5])
        conn, pb = hf & 0x0FFF, (hf >> 12) & 0x3
        payload = pkt[5:]
        if pb in (0b00, 0b10):  # first fragment
            l2len = struct.unpack("<H", payload[:2])[0]
            partial[conn] = bytearray(payload)
            need[conn] = l2len + 4
        elif conn in partial:  # continuation
            partial[conn] += payload
        else:
            continue
        if len(partial[conn]) >= need[conn]:
            frame = bytes(partial.pop(conn))[:need.pop(conn)]
            cid = struct.unpack("<H", frame[2:4])[0]
            att = frame[4:]
            if cid == ATT_CID and att and att[0] in (ATT_WRITE_REQ, ATT_WRITE_CMD):
                yield conn, struct.unpack("<H", att[1:3])[0], att[3:]


def main() -> None:
    log, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    streams: dict[tuple[int, int], bytearray] = collections.defaultdict(bytearray)
    counts: collections.Counter = collections.Counter()
    for conn, h, val in att_writes(log.read_bytes()):
        streams[(conn, h)] += val
        counts[(conn, h)] += 1
    for (conn, h), buf in sorted(streams.items(), key=lambda kv: -len(kv[1])):
        f = out / f"conn{conn:03x}_handle{h:04x}.bin"
        f.write_bytes(buf)
        print(f"{f.name}: {counts[(conn, h)]} writes, {len(buf)} bytes, sha256 {hashlib.sha256(buf).hexdigest()[:16]}")

    if len(sys.argv) > 3:
        biggest = bytes(max(streams.values(), key=len))
        with zipfile.ZipFile(sys.argv[3]) as z:
            for name in z.namelist():
                if name.endswith((".dat", ".bin")):
                    part = z.read(name)
                    idx = biggest.rfind(part)
                    print(f"{name}: {len(part)} bytes -> {'FOUND at offset ' + str(idx) if idx >= 0 else 'NOT found'}")


if __name__ == "__main__":
    main()
