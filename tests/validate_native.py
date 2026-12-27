#!/usr/bin/env python3
"""Emulate the actual compiled PPC diagnostic, with a simulated I2C device.
This models packet storage and bus transactions, NOT the real HDMI device.
"""

import struct, sys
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

BASE = 0xCD800000
SCL = 0x4000
SDA = 0x8000
MASK = SCL | SDA
DOL, ELF = map(Path, sys.argv[1:])
raw = DOL.read_bytes()
h = struct.unpack_from(">57I", raw)
with ELF.open("rb") as f:
    syms = {s.name: s["st_value"] for s in ELFFile(f).get_section_by_name(".symtab").iter_symbols()}
end = 0x80E00000
result = 0x80D01000
expect_addr = 0x80D02000
F709 = bytes.fromhex("82 02 0d 87 30 a8 00 10 00") + bytes(8)
F601 = bytes.fromhex("82 02 0d c7 30 68 00 10 00") + bytes(8)
F480 = bytes.fromhex("82 02 0d f4 10 68 00 03 00") + bytes(8)


def packet(frame, idx, value):
    a = bytearray(frame)
    a[idx] = value
    a[3] = 0
    a[3] = (-sum(a)) & 255
    return bytes(a)


F720 = packet(F709, 7, 4)
F444 = packet(F709, 4, 0x50)
assert sum(F709) % 256 == sum(F601) % 256 == sum(F480) % 256 == 0


def u32(x):
    return struct.pack(">I", x)


class Bus:
    def __init__(self, scenario, frame):
        self.scenario = scenario
        self.out = 0x15A3C000
        self.oe = 0x1234C000
        self.prevout = self.out
        self.prevoe = self.oe
        self.sda_slave = 1
        self.phase = "idle"
        self.n = 0
        self.byte = 0
        self.idx = 0
        self.reads = 0
        self.pointer = None
        self.trace = []
        self.io = []
        self.reg3 = 0xDB if scenario == "bit_set" else 0x9B
        self.reg4 = 0x35
        self.reg_reads = 0
        self.avi_reads = 0
        self.ack = 1
        self.after = "idle"
        self.addresses = 0
        self.ptrwrites = 0
        self.errors = []
        self.store = bytearray(frame)
        self.current_read = bytes(frame)
        self.writes = []
        self.write_index = 0
        self.partial_done = False

    def wires(self):
        scl = 0 if self.oe & SCL and not self.out & SCL else 1
        sda = (0 if self.oe & SDA and not self.out & SDA else 1) & self.sda_slave
        if self.scenario == "stuck":
            sda = 0
        return scl, sda

    def input(self):
        c, d = self.wires()
        return 0x00001000 | (SCL if c else 0) | (SDA if d else 0)

    def update(self, off, val):
        oldc, oldd = self.wires()
        oldmasterd = 0 if self.oe & SDA and not self.out & SDA else 1
        if off == 0xC0:
            assert (val & ~MASK) == (self.prevout & ~MASK)
            self.out = val
        elif off == 0xC4:
            assert (val & ~MASK) == (self.prevoe & ~MASK)
            self.oe = val
        else:
            raise AssertionError(hex(off))
        newc, newd = self.wires()
        newmasterd = 0 if self.oe & SDA and not self.out & SDA else 1
        if oldc and newc and oldmasterd != newmasterd:
            if not newmasterd:
                self.phase = "address"
                self.n = 0
                self.byte = 0
                self.sda_slave = 1
                self.trace.append("start")
            elif self.sda_slave:
                self.phase = "idle"
                self.sda_slave = 1
                self.trace.append("stop")
            return
        if not oldc and newc:
            if self.phase in ("address", "pointer", "payload"):
                self.byte = (self.byte << 1) | newd
                self.n += 1
                if self.n == 8:
                    b = self.byte
                    self.trace.append(("tx", b))
                    self.ack = 0
                    if self.phase == "address":
                        if b == 0x72:
                            self.addresses += 1
                            self.after = "pointer"
                            self.ack = int(self.scenario == "nack")
                        elif b == 0x73 and self.pointer is not None:
                            self.reads += 1
                            self.idx = 0
                            self.after = "send"
                            self.io.append(("R", self.pointer))
                            self.ack = int(
                                self.scenario == "nack_read"
                                or self.scenario == f"nack_r{self.pointer:02x}"
                            )
                            if self.pointer == 0x10:
                                self.avi_reads += 1
                                if self.scenario == "changed" and self.avi_reads == 3:
                                    self.store[:] = F720
                                self.current_read = (
                                    F601
                                    if self.scenario == "different" and self.avi_reads == 2
                                    else bytes(self.store)
                                )
                            else:
                                self.reg_reads += 1
                                self.current_read = bytes(
                                    [self.reg3 if self.pointer == 3 else self.reg4]
                                )
                        else:
                            self.ack = 1
                            self.after = "idle"
                            self.errors.append(("wrong address", b))
                    elif self.phase == "pointer":
                        assert b in (3, 4, 0x10)
                        self.pointer = b
                        self.ptrwrites += 1
                        self.after = "payload"
                        self.write_index = 0
                    else:
                        i = self.write_index
                        assert i < (17 if self.pointer == 0x10 else 1)
                        if i == 0:
                            self.writes.append(bytearray())
                            self.io.append(("W", self.pointer, self.writes[-1]))
                        self.after = "payload"
                        if (
                            self.pointer == 0x10
                            and self.scenario == "partial"
                            and i == 5
                            and not self.partial_done
                        ) or self.scenario == f"nack_w{self.pointer:02x}":
                            self.partial_done = True
                            self.ack = 1
                            self.after = "idle"
                        else:
                            self.writes[-1].append(b)
                            if self.pointer == 0x10:
                                if self.scenario != "ignore":
                                    self.store[i] = b
                            elif self.pointer == 3:
                                self.reg3 = b
                            # Register 4 may be W1C. Actual semantics unknown: model only ACK.
                            elif self.pointer == 4:
                                assert b == 0xF9
                            self.write_index += 1
                    self.phase = "ack_prepare"
            elif self.phase == "ack_clock":
                self.phase = "ack_done"
            elif self.phase == "send":
                self.n += 1
                if self.n == 8:
                    self.phase = "send_done"
            elif self.phase == "master_ack":
                self.trace.append(("rx_ack", newd))
                self.ack = newd
                self.phase = "master_ack_done"
        elif oldc and not newc:
            if self.phase == "ack_prepare":
                self.sda_slave = self.ack
                self.phase = "ack_clock"
            elif self.phase == "ack_done":
                self.sda_slave = 1
                self.phase = self.after if not self.ack else "idle"
                self.n = 0
                self.byte = 0
                if self.phase == "send":
                    self.sda_slave = (self.current_read[self.idx] >> 7) & 1
            elif self.phase == "send":
                self.sda_slave = (self.current_read[self.idx] >> (7 - self.n)) & 1
            elif self.phase == "send_done":
                self.sda_slave = 1
                self.phase = "master_ack"
            elif self.phase == "master_ack_done":
                if self.ack:
                    self.phase = "idle"
                    self.sda_slave = 1
                else:
                    self.idx += 1
                    assert self.idx < len(self.current_read)
                    self.n = 0
                    self.phase = "send"
                    self.sda_slave = (self.current_read[self.idx] >> 7) & 1


def run(
    name,
    scenario,
    frame,
    action,
    expected_packet,
    expected_code,
    expected_store,
    expected_io,
    expected_step,
    expected_reg3,
):
    u = Uc(UC_ARCH_PPC, UC_MODE_PPC32 | UC_MODE_BIG_ENDIAN)
    u.mem_map(0x80000000, 0x1000000)
    u.mem_map(BASE, 0x1000)
    for o, a, n in zip(h[:18], h[18:36], h[36:54]):
        if n:
            u.mem_write(a, raw[o : o + n])
    bus = Bus(scenario, frame)

    def memread(uc, access, a, size, val, data):
        off = a - BASE
        v = {
            0xC0: bus.out,
            0xC4: bus.oe,
            0xC8: bus.input(),
            0x5A0: 0 if scenario == "notwii" else 0xCAFE0001,
        }[off]
        uc.mem_write(a, u32(v))

    def memwrite(uc, access, a, size, val, data):
        assert size == 4
        bus.update(a - BASE, val)

    def code(uc, addr, size, data):
        if addr == syms["delay_us"]:
            uc.reg_write(UC_PPC_REG_PC, uc.reg_read(UC_PPC_REG_LR))

    u.hook_add(UC_HOOK_MEM_READ, memread, begin=BASE, end=BASE + 0xFFF)
    u.hook_add(UC_HOOK_MEM_WRITE, memwrite, begin=BASE, end=BASE + 0xFFF)
    u.hook_add(UC_HOOK_CODE, code)
    if expected_packet is not None:
        u.mem_write(expect_addr, expected_packet)
    for reg, val in [
        (UC_PPC_REG_1, 0x80D00000),
        (UC_PPC_REG_3, result),
        (UC_PPC_REG_4, action),
        (UC_PPC_REG_5, expect_addr if expected_packet is not None else 0),
        (UC_PPC_REG_LR, end),
    ]:
        u.reg_write(reg, val)
    try:
        u.emu_start(syms["operate"], end, count=4000000)
    except Exception:
        print("PC", hex(u.reg_read(UC_PPC_REG_PC)), bus.trace)
        raise
    r = bytes(u.mem_read(result, 48))
    code, n = struct.unpack_from(">II", r[:8])
    assert u.reg_read(UC_PPC_REG_PC) == end
    assert code == expected_code, (name, code, n, bus.trace, r.hex())
    assert bus.out == bus.prevout and bus.oe == bus.prevoe and not bus.errors
    assert bytes(bus.store) == expected_store, (name, bus.store.hex(), expected_store.hex())
    actual = [(x[0], x[1], bytes(x[2])) if len(x) == 3 else x for x in bus.io]
    assert actual == expected_io, (name, actual, expected_io)
    assert r[42] == expected_step, (name, r.hex())
    assert bus.reg3 == expected_reg3, (name, hex(bus.reg3))
    if code == 0:
        assert n == 17 and r[8:25] == expected_store and r[25:42] == expected_store
        if expected_step == 5:
            assert r[43:48] == bytes(
                [0x35, 0xDB if scenario == "bit_set" else 0x9B, 0xDB, 0xDB, 1]
            ), (name, r.hex())
    if scenario not in ("nack", "nack_read", "stuck", "notwii", "nack_r04", "nack_r03"):
        expected_reads = sum(x[0] == "R" for x in expected_io)
        assert bus.trace.count(("rx_ack", 1)) == expected_reads
        assert bus.trace.count(("rx_ack", 0)) == 16 * sum(x[:2] == ("R", 0x10) for x in expected_io)
    print(name, "OK", code, n, "step", r[42], r[8:25].hex())


R = lambda reg: ("R", reg)
W = lambda reg, val: ("W", reg, val)
avi_reads = [R(0x10), R(0x10)]
tail = [R(4), W(4, b"\xf9"), R(3), W(3, b"\xdb")]
seq = lambda target: avi_reads + [W(0x10, target)] + tail + avi_reads + [R(3)]
cases = [
    ("read-only HD", "normal", F709, 0, None, 0, F709, avi_reads + [R(3)], 0, 0x9B),
    ("apply 1080p", "normal", F709, 1, F709, 0, F601, seq(F601), 5, 0xDB),
    ("restore 1080p", "normal", F601, 2, F601, 0, F709, seq(F709), 5, 0xDB),
    (
        "already 601 - still run native sequence",
        "normal",
        F601,
        1,
        F601,
        0,
        F601,
        seq(F601),
        5,
        0xDB,
    ),
    (
        "already 709 - still run native sequence",
        "normal",
        F709,
        2,
        F709,
        0,
        F709,
        seq(F709),
        5,
        0xDB,
    ),
    ("reg3 AVI bit already set", "bit_set", F709, 1, F709, 0, F601, seq(F601), 5, 0xDB),
    (
        "apply 720p",
        "normal",
        F720,
        1,
        F720,
        0,
        packet(F720, 5, 0x68),
        seq(packet(F720, 5, 0x68)),
        5,
        0xDB,
    ),
    (
        "apply 444",
        "normal",
        F444,
        1,
        F444,
        0,
        packet(F444, 5, 0x68),
        seq(packet(F444, 5, 0x68)),
        5,
        0xDB,
    ),
    ("480p RGB read-only", "normal", F480, 0, None, 0, F480, avi_reads, 0, 0x9B),
    ("480p RGB blocked", "normal", F480, 1, F480, 11, F480, avi_reads, 0, 0x9B),
    (
        "bad checksum blocked",
        "normal",
        F709[:3] + b"\x00" + F709[4:],
        1,
        F709,
        10,
        F709[:3] + b"\x00" + F709[4:],
        avi_reads,
        0,
        0x9B,
    ),
    ("stale expected blocked", "normal", F709, 1, F601, 12, F709, avi_reads, 0, 0x9B),
    ("missing expected blocked", "normal", F709, 1, None, 12, F709, avi_reads, 0, 0x9B),
    ("mismatched reads", "different", F709, 1, F709, 8, F709, avi_reads, 0, 0x9B),
    ("write ignored", "ignore", F709, 1, F709, 14, F709, seq(F601), 5, 0xDB),
    (
        "partial write stops - no tail",
        "partial",
        F709,
        1,
        F709,
        13,
        F601[:5] + F709[5:],
        avi_reads + [W(0x10, F601[:5])],
        0,
        0x9B,
    ),
    ("mode changes - no stale rollback", "changed", F709, 1, F709, 14, F720, seq(F601), 5, 0xDB),
    (
        "reg4 read NACK",
        "nack_r04",
        F709,
        1,
        F709,
        16,
        F601,
        avi_reads + [W(0x10, F601), R(4)] + avi_reads,
        1,
        0x9B,
    ),
    (
        "reg4 write NACK",
        "nack_w04",
        F709,
        1,
        F709,
        16,
        F601,
        avi_reads + [W(0x10, F601), R(4), W(4, b"")] + avi_reads,
        2,
        0x9B,
    ),
    (
        "reg3 read NACK",
        "nack_r03",
        F709,
        1,
        F709,
        16,
        F601,
        avi_reads + [W(0x10, F601)] + tail[:3] + avi_reads,
        3,
        0x9B,
    ),
    (
        "reg3 write NACK",
        "nack_w03",
        F709,
        1,
        F709,
        16,
        F601,
        avi_reads + [W(0x10, F601)] + tail[:3] + [W(3, b"")] + avi_reads,
        4,
        0x9B,
    ),
    (
        "preflight control read NACK",
        "nack_r03",
        F709,
        0,
        None,
        17,
        F709,
        avi_reads + [R(3)],
        0,
        0x9B,
    ),
    ("address NACK", "nack", F709, 1, F709, 4, F709, [], 0, 0x9B),
    ("read NACK", "nack_read", F709, 1, F709, 6, F709, [R(0x10)], 0, 0x9B),
    ("stuck SDA", "stuck", F709, 1, F709, 2, F709, [], 0, 0x9B),
    ("not Wii U", "notwii", F709, 1, F709, 1, F709, [], 0, 0x9B),
]
for case in cases:
    run(*case)
