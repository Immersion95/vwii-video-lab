#!/usr/bin/env python3
"""Execute the actual INI hook and injected PPC instructions in Unicorn.
The hook is synthetic; the original VI wait and real hardware/timebase are not emulated."""

import argparse, struct
from pathlib import Path
from unicorn import (
    Uc,
    UC_ARCH_PPC,
    UC_MODE_PPC32,
    UC_MODE_BIG_ENDIAN,
    UC_HOOK_CODE,
    UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE,
)
from unicorn.ppc_const import *
from elftools.elf.elffile import ELFFile
import generate_ini as g
from bus_model import Bus, F709, F601, F720, F480, F444, packet, u32, MASK, SCL, SDA

MMIO = 0xCD800000
args = argparse.ArgumentParser()
args.add_argument("compiled", type=Path)
args.add_argument("ini", type=Path)
args.add_argument("version", type=int, choices=[608, 609, 610])
p = args.parse_args()
region = g.REGIONS[p.version]
hacks = g.parse_ini(p.ini.read_text())
chosen = g.select(hacks, p.version, g.TITLE)
assert len(chosen) == 2
patched, offsets = g.simulate(bytes.fromhex(region.signature_hex), chosen)
wifi = g.select(hacks, p.version, "Wiimmfi Patch v4")
assert len(wifi) == 2
wifi_offsets = [(p.offset, bytes(p.data)) for h in wifi for p in h.patches if p.offset is not None]
assert all(not g.overlap(a, len(b), c, len(d)) for a, b in offsets for c, d in wifi_offsets)
original, hook = region.original_wait, region.hook
code = g.read_payload(p.compiled, p.version)
with (p.compiled / f"payload_{p.version}.elf").open("rb") as f:
    syms = {s.name: s["st_value"] for s in ELFFile(f).get_section_by_name(".symtab").iter_symbols()}
R = lambda r: ("R", r)
W = lambda r, b: ("W", r, b)
reads = [R(0x10), R(0x10)]
pre = reads + [R(3)]
tail = [R(4), W(4, b"\xf9"), R(3), W(3, b"\xdb")]
seq = lambda target: pre + reads + [W(0x10, target)] + tail + reads + [R(3)]
bad = F709[:3] + b"\0" + F709[4:]
F50 = packet(F709, 7, 31)
rgb = packet(F709, 4, 0x10)
no_color = packet(F709, 5, 0x28)
unsupported = packet(F709, 7, 5)
cases = [
    ("1080p 709 -> 601", "normal", F709, F601, seq(F601)),
    ("720p 709 -> 601", "normal", F720, packet(F720, 5, 0x68), seq(packet(F720, 5, 0x68))),
    ("1080p50 709 -> 601", "normal", F50, packet(F50, 5, 0x68), seq(packet(F50, 5, 0x68))),
    ("YCbCr444", "normal", F444, packet(F444, 5, 0x68), seq(packet(F444, 5, 0x68))),
    ("reg3 bit already set", "bit_set", F709, F601, seq(F601)),
    ("already 601 - no write", "normal", F601, F601, reads),
    ("already 601 with control NACK - no control access", "nack_r03", F601, F601, reads),
    ("480p RGB - no write", "normal", F480, F480, reads),
    ("HD RGB - no write", "normal", rgb, rgb, reads),
    ("unsupported VIC - no write", "normal", unsupported, unsupported, reads),
    ("no colorimetry - no write", "normal", no_color, no_color, reads),
    ("bad checksum - no write", "normal", bad, bad, reads),
    ("unstable reads - no write", "different", F709, F709, reads),
    ("frame changed before write - no write", "changed", F709, F720, pre + reads),
    ("control read NACK - no write", "nack_r03", F709, F709, pre),
    ("address NACK - no write", "nack", F709, F709, []),
    ("read NACK - no write", "nack_read", F709, F709, [R(0x10)]),
    ("stuck SDA - no write", "stuck", F709, F709, []),
    ("stuck SCL - no write", "scl_stuck", F709, F709, []),
    ("not Wii U - no write", "notwii", F709, F709, []),
    ("write ignored - no additional attempt", "ignore", F709, F709, seq(F601)),
    (
        "partial write - no tail",
        "partial",
        F709,
        F601[:5] + F709[5:],
        pre + reads + [W(0x10, F601[:5])],
    ),
    (
        "control 4 read NACK - no further control write",
        "nack_r04",
        F709,
        F601,
        pre + reads + [W(0x10, F601), R(4)] + reads,
    ),
    (
        "control 4 write NACK - no further control write",
        "nack_w04",
        F709,
        F601,
        pre + reads + [W(0x10, F601), R(4), W(4, b"")] + reads,
    ),
    (
        "control 3 write NACK - no repeat",
        "nack_w03",
        F709,
        F601,
        pre + reads + [W(0x10, F601)] + tail[:3] + [W(3, b"")] + reads,
    ),
]
for name, scenario, frame, target, expected in cases:
    u = Uc(UC_ARCH_PPC, UC_MODE_PPC32 | UC_MODE_BIG_ENDIAN)
    u.mem_map(0x80000000, 0x1800000)
    u.mem_map(MMIO, 0x1000)
    u.mem_write(hook, patched) # Synthetic verified hook signature, not a full menu.
    for a, b in wifi_offsets + offsets:
        u.mem_write(a, b)
    assert bytes(u.mem_read(g.BASE, len(code))) == code
    bus = Bus(scenario, frame)
    # Exact stock menu GPIO IN/OE/OUT setup (plus tested unrelated preservation).
    bus.out = bus.prevout = 0xC000
    bus.oe = bus.prevoe = 0xC320
    if scenario == "scl_stuck":
        wires = bus.wires
        bus.wires = lambda: (0, wires()[1])
    mmio_reads = []
    delays = []
    wait_calls = []

    def memread(uc, access, a, size, val, data):
        off = a - MMIO
        mmio_reads.append(off)
        assert size == 4
        v = {
            0xC0: bus.out,
            0xC4: bus.oe,
            0xC8: bus.input(),
            0x5A0: 0 if scenario == "notwii" else 0xCAFE0001,
        }[off]
        uc.mem_write(a, u32(v))

    def memwrite(uc, access, a, size, val, data):
        assert size == 4
        bus.update(a - MMIO, val)

    def visit(uc, addr, size, data):
        if addr == syms["delay_us"]:
            delays.append(uc.reg_read(UC_PPC_REG_3))
            uc.reg_write(UC_PPC_REG_PC, uc.reg_read(UC_PPC_REG_LR))
        elif addr == original:
            wait_calls.append(addr)
            uc.emu_stop()

    u.hook_add(UC_HOOK_MEM_READ, memread, begin=MMIO, end=MMIO + 0xFFF)
    u.hook_add(UC_HOOK_MEM_WRITE, memwrite, begin=MMIO, end=MMIO + 0xFFF)
    u.hook_add(UC_HOOK_CODE, visit)
    regs = {globals()[f"UC_PPC_REG_{i}"]: 0x10203040 + i * 0x1234 for i in range(32)}
    regs[UC_PPC_REG_1] = {608: 0x816DA0E0, 609: 0x816AA9A0, 610: 0x816AC880}[p.version] - 0x800
    regs.update(
        {
            UC_PPC_REG_CR: 0x5A5A1234,
            UC_PPC_REG_CTR: 0x12345678,
            UC_PPC_REG_XER: 0x65,
            UC_PPC_REG_MSR: 0x8000,
            UC_PPC_REG_LR: 0x81234560,
        }
    )
    for r, v in regs.items():
        u.reg_write(r, v)
    # Unicorn keeps XER flags separately from its raw XER register field.
    # Initialize and verify SO/OV/CA through actual PPC instructions.
    scratch = 0x80010000
    u.mem_write(scratch, bytes.fromhex("7c0103a67c0102a6"))  # mtxer r0; mfxer r0
    u.reg_write(UC_PPC_REG_0, 0xE0000065)
    u.emu_start(scratch, scratch + 8, count=2)
    assert u.reg_read(UC_PPC_REG_0) == 0xE0000065
    u.reg_write(UC_PPC_REG_0, regs[UC_PPC_REG_0])
    u.emu_start(hook, original + 4, count=4000000)
    assert wait_calls == [original] and u.reg_read(UC_PPC_REG_PC) == original, (
        name,
        "no tail call",
    )
    regs[UC_PPC_REG_LR] = hook + 4
    for r, v in regs.items():
        assert u.reg_read(r) == v, (name, "register clobber", r, hex(v), hex(u.reg_read(r)))
    u.emu_start(scratch + 4, scratch + 8, count=1)
    assert u.reg_read(UC_PPC_REG_0) == 0xE0000065, (
        name,
        "XER SO/OV/CA clobber",
        hex(u.reg_read(UC_PPC_REG_0)),
    )
    actual = [(x[0], x[1], bytes(x[2])) if len(x) == 3 else x for x in bus.io]
    assert actual == expected, (name, actual, expected)
    assert bytes(bus.store) == target, (name, bus.store.hex(), target.hex())
    assert bus.out == bus.prevout and bus.oe == bus.prevoe and not bus.errors
    for a, b in wifi_offsets:
        assert bytes(u.mem_read(a, len(b))) == b
    print(
        f'PASS: {name}; {len([x for x in actual if x[0]=="W"])} write transactions; {sum(delays)} us modeled delays; context and GPIO restored'
    )
print(
    f"PASS: v{p.version}: {len(cases)} cases, original retrace entry, complete PPC integer context and all Wiimmfi payload bytes preserved."
)
