#!/usr/bin/env python3
"""Raw-decode a Nordic Secure DFU init packet (.dat), which is a protobuf
message following Nordic's dfu-cc.proto. No schema needed: we walk wire types
and overlay the known dfu-cc field names.

Usage: python3 -I dat_decode.py <file.dat> [...]
"""
import sys, struct

def read_varint(b, i):
    shift = 0; val = 0
    while True:
        x = b[i]; i += 1
        val |= (x & 0x7F) << shift
        if not (x & 0x80): break
        shift += 7
    return val, i

def parse(b, i=0, end=None):
    """Return list of (field_no, wire_type, value)."""
    if end is None: end = len(b)
    out = []
    while i < end:
        key, i = read_varint(b, i)
        fn = key >> 3; wt = key & 7
        if wt == 0:
            v, i = read_varint(b, i); out.append((fn, wt, v))
        elif wt == 2:
            ln, i = read_varint(b, i); v = b[i:i+ln]; i += ln
            out.append((fn, wt, v))
        elif wt == 5:
            v = struct.unpack_from('<I', b, i)[0]; i += 4
            out.append((fn, wt, v))
        elif wt == 1:
            v = struct.unpack_from('<Q', b, i)[0]; i += 8
            out.append((fn, wt, v))
        else:
            raise ValueError(f"wire type {wt} at {i}")
    return out

INIT_FIELDS = {1:'fw_version',2:'hw_version',3:'sd_req',4:'type',5:'sd_size',
               6:'bl_size',7:'app_size',8:'hash',9:'is_debug',10:'boot_validation'}
FWTYPE = {0:'APPLICATION',1:'SOFTDEVICE',2:'BOOTLOADER',3:'SOFTDEVICE_BOOTLOADER',4:'EXTERNAL_APPLICATION'}
HASHTYPE = {0:'NO_HASH',1:'CRC',2:'SHA128',3:'SHA256',4:'SHA512'}
SIGTYPE = {0:'ECDSA_P256_SHA256',1:'ED25519'}

def dump(path):
    b = open(path,'rb').read()
    print(f"\n=== {path}  ({len(b)} bytes) ===")
    top = parse(b)
    for fn, wt, v in top:
        if fn == 1 and wt == 2:  # Command command
            print(" Packet.command (unsigned)")
            dump_command(v, "  ")
        elif fn == 2 and wt == 2:  # SignedCommand
            print(" Packet.signed_command")
            dump_signed(v, "  ")
        else:
            print(f" field {fn} wt {wt} = {v!r}")

def dump_signed(b, ind):
    for fn, wt, v in parse(b):
        if fn == 1 and wt == 2:
            print(f"{ind}command:")
            dump_command(v, ind+"  ")
        elif fn == 2 and wt == 0:
            print(f"{ind}signature_type = {v} ({SIGTYPE.get(v,'?')})")
        elif fn == 3 and wt == 2:
            print(f"{ind}signature ({len(v)} bytes) = {v.hex()}")
        else:
            print(f"{ind}field {fn} wt {wt} = {v!r}")

def dump_command(b, ind):
    for fn, wt, v in parse(b):
        if fn == 1 and wt == 0:
            print(f"{ind}op_code = {v}")
        elif fn == 2 and wt == 2:
            print(f"{ind}init:")
            dump_init(v, ind+"  ")
        else:
            print(f"{ind}field {fn} wt {wt} = {v!r}")

def dump_init(b, ind):
    for fn, wt, v in parse(b):
        name = INIT_FIELDS.get(fn, f'f{fn}')
        if fn == 4 and wt == 0:
            print(f"{ind}{name} = {v} ({FWTYPE.get(v,'?')})")
        elif fn == 8 and wt == 2:
            print(f"{ind}{name}:")
            for hfn, hwt, hv in parse(v):
                if hfn == 1 and hwt == 0:
                    print(f"{ind}  hash_type = {hv} ({HASHTYPE.get(hv,'?')})")
                elif hfn == 2 and hwt == 2:
                    print(f"{ind}  hash ({len(hv)} bytes) = {hv.hex()}")
                else:
                    print(f"{ind}  field {hfn} wt {hwt} = {hv!r}")
        elif wt == 2:
            print(f"{ind}{name} ({len(v)} bytes) = {v.hex()}")
        else:
            print(f"{ind}{name} = {v}")

if __name__ == '__main__':
    for p in sys.argv[1:]:
        dump(p)
