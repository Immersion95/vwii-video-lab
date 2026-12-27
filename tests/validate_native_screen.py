#!/usr/bin/env python3
"""Check actual compiled framebuffer output in both colorimetries.
The chart region must be byte-for-byte identical, including chroma.
Only the text below the chart may change."""

import struct, sys, hashlib
from pathlib import Path
from unicorn import Uc, UC_ARCH_PPC, UC_MODE_PPC32, UC_MODE_BIG_ENDIAN, UC_HOOK_CODE
from unicorn.ppc_const import *
from elftools.elf.elffile import ELFFile

raw = Path(sys.argv[1]).read_bytes()
h = struct.unpack_from(">57I", raw)
with open(sys.argv[2], "rb") as f:
    syms = {s.name: s["st_value"] for s in ELFFile(f).get_section_by_name(".symtab").iter_symbols()}
fb = 0x80300000
data = 0x80E01000
end = 0x80E00000
size = 640 * 480 * 2
f709 = bytes.fromhex("82 02 0d 87 30 a8 00 10 00") + bytes(8)
f601 = bytes.fromhex("82 02 0d c7 30 68 00 10 00") + bytes(8)
reference = None
previews = []
for case, frame, message in [
    (0, f601, "BT.601 VERIFIED AFTER 5 SECONDS"),
    (0, f709, "BT.709 VERIFIED AFTER 5 SECONDS"),
    (4, f709, "ENCODER NO ACK"),
    (10, f709, "INVALID CHECKSUM"),
    (16, f709, "NATIVE SEQUENCE FAILED - REBOOT"),
]:
    u = Uc(UC_ARCH_PPC, UC_MODE_PPC32 | UC_MODE_BIG_ENDIAN)
    u.mem_map(0x80000000, 0x1000000)
    for o, a, n in zip(h[:18], h[18:36], h[36:54]):
        if n:
            u.mem_write(a, raw[o : o + n])
    u.mem_write(data, struct.pack(">5I", fb, 320, size, 0, 12))
    u.mem_write(data + 64, struct.pack(">II", 0, 17) + f709 + f709)
    u.mem_write(
        data + 128,
        struct.pack(">II", case, 0 if case == 4 else 17)
        + frame
        + frame
        + bytes([5 if case == 0 else 2, 0x35, 0x9B, 0xDB, 0xDB, 1 if case == 0 else 0]),
    )
    u.mem_write(data + 192, message.encode() + b"\0")
    u.mem_write(fb - 8, b"GUARD123")
    u.mem_write(fb + size, b"GUARD456")

    def code(uc, addr, n, ud):
        if addr == syms["PPCDCacheFlushAsync"]:
            assert uc.reg_read(UC_PPC_REG_3) == fb and uc.reg_read(UC_PPC_REG_4) == size
            uc.reg_write(UC_PPC_REG_PC, uc.reg_read(UC_PPC_REG_LR))

    u.hook_add(UC_HOOK_CODE, code)
    for reg, v in [
        (UC_PPC_REG_1, 0x80D00000),
        (UC_PPC_REG_LR, end),
        (UC_PPC_REG_3, data),
        (UC_PPC_REG_4, data + 128),
        (UC_PPC_REG_5, data + 192),
    ]:
        u.reg_write(reg, v)
    u.emu_start(syms["show"], end, count=4000000)
    assert u.reg_read(UC_PPC_REG_PC) == end, hex(u.reg_read(UC_PPC_REG_PC))
    assert (
        bytes(u.mem_read(fb - 8, 8)) == b"GUARD123"
        and bytes(u.mem_read(fb + size, 8)) == b"GUARD456"
    )
    pix = bytes(u.mem_read(fb, size))
    assert pix.count(bytes.fromhex("e680e680")) > 100
    # Whole chart and margins (not just display RGB): compare exact YUYV bytes.
    chart = pix[(12 + 72) * 1280 : (12 + 338) * 1280]
    assert len(set(chart)) > 20
    assert (
        len(set(chart[i : i + 4] for i in range(0, len(chart), 4))) == 21
    )  # 12 colors, 8 grays, paper
    if reference is None:
        reference = chart
    assert chart == reference
    if case == 0:
        previews.append(pix)
    print("screen", case, message, "fixed chart SHA256", hashlib.sha256(chart).hexdigest())
assert previews[0] != previews[1]  # status text conveys mode
if len(sys.argv) > 3:
    # Raw exact framebuffer for offline visualization only.
    Path(sys.argv[3]).write_bytes(previews[0])
