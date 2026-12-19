#!/usr/bin/env python3
"""Cheap Unicorn trial: emulate the Themis Ultra application from its reset
vector until the FIRST access to a hardware peripheral (>=0x40000000),
the SoftDevice SVC region, or a fault. Demonstrates how far whole-firmware
emulation gets before it needs peripheral/SoftDevice modelling.

NOTE: the application expects SoftDevice S132 7.2.0 mapped at 0x0..0x26000.
We do NOT have it; we only map flash at 0x26000 and a RAM region, so the very
first SoftDevice call (SVC) or MMIO poke is the natural stopping point.

Usage: python3 -I emu_trial.py <app.bin>
"""
import sys, struct
from unicorn import *
from unicorn.arm_const import *

APP_BASE = 0x26000
code = open(sys.argv[1], 'rb').read()
sp0, reset = struct.unpack_from('<II', code, 0)

mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
# Map flash region 0x0..0x80000 (SoftDevice area zero-filled, app at 0x26000)
mu.mem_map(0x00000000, 0x80000)
mu.mem_write(APP_BASE, code)
# RAM 0x20000000..0x20010000 (64 KiB)
mu.mem_map(0x20000000, 0x10000)

first = {}
def log_first(kind, addr, pc):
    if kind not in first:
        first[kind] = (addr, pc)

def hook_mem(uc, access, address, size, value, user):
    # Real nRF52 peripherals live at 0x40000000-0x50000000. Stop at the first one.
    if 0x40000000 <= address < 0x50000000:
        pc = uc.reg_read(UC_ARM_REG_PC)
        log_first('PERIPH', address, pc)
        print(f"[first nRF PERIPHERAL MMIO] pc=0x{pc:08x} {'write' if access==UC_MEM_WRITE else 'read'} "
              f"addr=0x{address:08x} size={size} val=0x{value:x}")
        uc.emu_stop()

def hook_intr(uc, intno, user):
    pc = uc.reg_read(UC_ARM_REG_PC)
    print(f"[SVC/interrupt] intno={intno} pc=0x{pc:08x}  (SoftDevice call region)")
    uc.emu_stop()

ninstr = [0]
def hook_code(uc, address, size, user):
    ninstr[0] += 1

mu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook_mem)
mu.hook_add(UC_HOOK_INTR, hook_intr)
mu.hook_add(UC_HOOK_CODE, hook_code)
mapped_lazy = set()
def hook_unmapped(uc, access, address, size, value, user):
    # Real nRF peripheral page? stop (handled by hook_mem normally, but unmapped here)
    if 0x40000000 <= address < 0x50000000:
        pc = uc.reg_read(UC_ARM_REG_PC)
        print(f"[first nRF PERIPHERAL MMIO - unmapped] pc=0x{pc:08x} addr=0x{address:08x}")
        uc.emu_stop(); return False
    # Lazily map any other region (FICR/UICR/SCS/ROM) with zeros and continue.
    page = address & ~0xFFF
    if page not in mapped_lazy:
        try:
            uc.mem_map(page, 0x1000)
            mapped_lazy.add(page)
            return True
        except UcError:
            pass
    uc.emu_stop(); return False
mu.hook_add(UC_HOOK_MEM_UNMAPPED, hook_unmapped)

mu.reg_write(UC_ARM_REG_SP, sp0)
print(f"reset=0x{reset:08x} sp0=0x{sp0:08x}; starting emulation...")
try:
    mu.emu_start(reset, 0, count=2_000_000)
except UcError as e:
    pc = mu.reg_read(UC_ARM_REG_PC)
    print(f"[UcError] {e} at pc=0x{pc:08x}")
print(f"instructions executed before stop: {ninstr[0]}")
