#!/usr/bin/env python3
"""Inspect a raw Cortex-M application image: vector table, inferred load base,
Thumb reset entry. nRF52832 + S132 7.2.0 => app base 0x26000 (SD occupies 0..0x26000).
Usage: python3 -I hdr.py <base_hex> <file.bin> [...]"""
import sys, struct

def info(base, path):
    b = open(path,'rb').read()
    sp, reset = struct.unpack_from('<II', b, 0)
    print(f"\n=== {path} ({len(b)} B) base=0x{base:x} ===")
    print(f" initial SP   = 0x{sp:08x}  ({'RAM ok' if 0x20000000 <= sp <= 0x20010000 else 'odd'})")
    print(f" reset vector = 0x{reset:08x}  (thumb {'yes' if reset&1 else 'NO'}) -> off 0x{reset&~1 - base:x}")
    # dump first 16 vectors
    vt = struct.unpack_from('<16I', b, 0)
    hdlrs = [v for v in vt[1:] if v]
    inrange = all(base <= (v&~1) < base+len(b) for v in hdlrs if v > 0x1000)
    print(f" vectors in [base,base+size): {inrange}")
    for i,v in enumerate(vt):
        tag = {0:'SP',1:'Reset',2:'NMI',3:'HardFault',11:'SVC',14:'PendSV',15:'SysTick'}.get(i,'')
        print(f"   [{i:2}] 0x{v:08x} {tag}")

if __name__ == '__main__':
    base = int(sys.argv[1], 16)
    for p in sys.argv[2:]:
        info(base, p)
