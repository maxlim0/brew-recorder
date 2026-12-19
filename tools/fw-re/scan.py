#!/usr/bin/env python3
"""Static scan of a raw Cortex-M (Thumb-2) image with capstone.

Subcommands:
  cmps <base> <bin>              list all cmp/cmn/sub/subs with immediate
  tbb  <base> <bin>              list tbb/tbh tables, decode entries
  disp <base> <bin>             find likely command dispatcher: windows of
                                 code with many distinct small-immediate cmps
  win  <base> <bin> <addr> <n>   disasm n instrs from addr
Usage: python3 -I scan.py <sub> 0x26000 app.bin [args]
"""
import sys
from capstone import *
from capstone.arm import *

def load(base, path):
    if isinstance(base, str): base = int(base, 16)
    code = open(path,'rb').read()
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.detail = True
    return code, base, md

def cmps(base, path):
    code, base, md = load(base, path)
    for insn in md.disasm(code, base):
        if insn.mnemonic in ('cmp','cmn','sub','subs','subw') and len(insn.operands)>=2:
            op = insn.operands[-1]
            if op.type == ARM_OP_IMM:
                print(f"0x{insn.address:08x} {insn.mnemonic:6} {insn.op_str}")

def read_tables(code, base, md):
    """Return list of (addr, kind, [entries], max_case_guess)."""
    out = []
    for insn in md.disasm(code, base):
        if insn.mnemonic in ('tbb','tbh'):
            tbl = insn.address + insn.size
            off = tbl - base
            out.append((insn.address, insn.mnemonic, tbl, off))
    return out

def tbb(base, path):
    code, base, md = load(base, path)
    tables = read_tables(code, base, md)
    for addr, kind, tbl, off in tables:
        # heuristic: read up to 48 byte entries (tbb) until an entry points before table
        ent = []
        if kind == 'tbb':
            for i in range(64):
                v = code[off+i]
                tgt = tbl + 2*v
                ent.append(v)
                # stop when we likely ran past table (big jump backward or 0)
            # trim: typical default repeats; print first 40
            print(f"\ntbb @0x{addr:08x} table@0x{tbl:08x}: bytes={bytes(ent[:40]).hex()}")
            # show distinct targets for first N
        else:
            import struct
            hs=[]
            for i in range(0,64,2):
                v = struct.unpack_from('<H', code, off+i)[0]
                hs.append(v)
            print(f"\ntbh @0x{addr:08x} table@0x{tbl:08x}: half={hs[:24]}")

def disp(base, path):
    """Slide a window; report windows with >=6 distinct cmp immediates in 0..0x40."""
    code, base, md = load(base, path)
    ev = []  # (addr, imm)
    for insn in md.disasm(code, base):
        if insn.mnemonic in ('cmp','cmn') and len(insn.operands)==2:
            op = insn.operands[1]
            if op.type == ARM_OP_IMM and 0 <= op.imm <= 0x40:
                ev.append((insn.address, op.imm))
    # cluster: group cmps within 120 bytes
    i=0; n=len(ev)
    while i < n:
        j=i; imms=set()
        while j < n and ev[j][0]-ev[i][0] < 160:
            imms.add(ev[j][1]); j+=1
        if len(imms) >= 7:
            print(f"0x{ev[i][0]:08x}..0x{ev[j-1][0]:08x}  {len(imms)} imms: {sorted(imms)}")
        i += 1

def win(base, path, addr, n):
    code, base, md = load(base, path)
    addr=int(addr,16); n=int(n)
    off=addr-base
    cnt=0
    for insn in md.disasm(code[off:off+n*4], addr):
        print(f"0x{insn.address:08x} {insn.bytes.hex():12} {insn.mnemonic:8} {insn.op_str}")
        cnt+=1
        if cnt>=n: break

if __name__=='__main__':
    sub=sys.argv[1]
    globals()[sub](*sys.argv[2:])
