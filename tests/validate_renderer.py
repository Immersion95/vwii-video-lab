#!/usr/bin/env python3
"""Check the real shared PPC font renderer against the original glyph data.

Exercise a nonzero panel origin, padded pitch, right and bottom clipping,
and guard bytes. No Wii hardware or HDMI signal is emulated in this test.
"""

import struct
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_PPC, UC_MODE_PPC32, UC_MODE_BIG_ENDIAN
from unicorn.ppc_const import (
    UC_PPC_REG_1,
    UC_PPC_REG_3,
    UC_PPC_REG_4,
    UC_PPC_REG_5,
    UC_PPC_REG_6,
    UC_PPC_REG_7,
    UC_PPC_REG_8,
    UC_PPC_REG_LR,
    UC_PPC_REG_PC,
)

if not __debug__:
    raise RuntimeError("Run validation without Python -O.")

dol = Path(sys.argv[1]).read_bytes()
with Path(sys.argv[2]).open("rb") as file:
    symbols = {
        s.name: s["st_value"] for s in ELFFile(file).get_section_by_name(".symtab").iter_symbols()
    }

FRAME = 0x80300000
SCREEN, TEXT, END, STACK = 0x80E01000, 0x80E02000, 0x80E00000, 0x80D00000
PITCH, HEIGHT = 352, 480
PANEL_X, PANEL_Y = 32, 12
SIZE = PITCH * HEIGHT * 4
INK = 0xE680E680
PAPER = b"\x20\x80\x20\x80"
HEADER = struct.unpack_from(">57I", dol)

cases = [
    ("normal text in a padded framebuffer", 26, 12, 614, b"HDMI TRACE"),
    ("one glyph fits at right edge", 630, 22, 640, b"AB"),
    ("one glyph fits in a narrower column", 254, 44, 264, b"AB"),
    ("no glyph fits", 632, 22, 640, b"A"),
    ("odd x rejected", 31, 22, 640, b"A"),
    ("out-of-panel right rejected", 26, 22, 642, b"A"),
    ("invalid narrow right rejected", 0, 22, 8, b"A"),
    ("bottom edge fits", 26, 442, 640, b"A"),
    ("bottom overflow rejected", 26, 443, 640, b"A"),
    ("large x rejected", 0xFFFFFFFE, 22, 640, b"A"),
]

for name, x, y, right, text in cases:
    cpu = Uc(UC_ARCH_PPC, UC_MODE_PPC32 | UC_MODE_BIG_ENDIAN)
    cpu.mem_map(0x80000000, 0x1000000)
    for offset, address, length in zip(HEADER[:18], HEADER[18:36], HEADER[36:54]):
        if length:
            cpu.mem_write(address, dol[offset : offset + length])
    cpu.mem_write(SCREEN, struct.pack(">5I", FRAME, PITCH, SIZE, PANEL_X, PANEL_Y))
    cpu.mem_write(TEXT, text + b"\x00")
    cpu.mem_write(FRAME - 8, b"GUARD123")
    cpu.mem_write(FRAME + SIZE, b"GUARD456")
    cpu.mem_write(FRAME, PAPER * (SIZE // 4))

    # Compute allowed pixels independently, from the unchanged runtime font.
    expected = bytearray(PAPER * (SIZE // 4))
    if 10 <= right <= 640 and y <= 442 and x % 2 == 0:
        for i, character in enumerate(text):
            left = x + 12 * i
            if left + 10 > right:
                break
            glyph = cpu.mem_read(symbols["glyphs"] + (character & 127) * 7, 7)
            for row, bits in enumerate(glyph):
                for column in range(5):
                    if bits & (16 >> column):
                        for dy in (0, 1):
                            offset = 4 * (
                                (PANEL_Y + y + row * 2 + dy) * PITCH
                                + (PANEL_X + left) // 2
                                + column
                            )
                            expected[offset : offset + 4] = struct.pack(">I", INK)

    for reg, value in (
        (UC_PPC_REG_1, STACK),
        (UC_PPC_REG_LR, END),
        (UC_PPC_REG_3, SCREEN),
        (UC_PPC_REG_4, x),
        (UC_PPC_REG_5, y),
        (UC_PPC_REG_6, right),
        (UC_PPC_REG_7, INK),
        (UC_PPC_REG_8, TEXT),
    ):
        cpu.reg_write(reg, value)
    cpu.emu_start(symbols["draw_text_until"], END, count=200000)
    assert cpu.reg_read(UC_PPC_REG_PC) == END, name
    assert cpu.mem_read(FRAME, SIZE) == expected, name
    assert cpu.mem_read(FRAME - 8, 8) == b"GUARD123", name
    assert cpu.mem_read(FRAME + SIZE, 8) == b"GUARD456", name
    print(f"PASS: {name}")

print(f"PASS: {len(cases)} bounded renderer cases, complete frame and guards identical.")
