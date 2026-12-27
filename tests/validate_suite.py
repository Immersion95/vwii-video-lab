#!/usr/bin/env python3
"""Exercise the actual PowerPC application with a modeled encoder and libogc.
Validate read-only traces, navigation, explicit writes and fixed chart pixels.
No claim is made about real HDMI output or timing on a physical console.
"""

import hashlib
import struct
import sys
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
from bus_model import Bus, BASE, F709, F601, F480, u32

raw = Path(sys.argv[1]).read_bytes()
h = struct.unpack_from(">57I", raw)
with open(sys.argv[2], "rb") as f:
    syms = {s.name: s["st_value"] for s in ELFFile(f).get_section_by_name(".symtab").iter_symbols()}

FB, MODE, END, BYTES, STACK = 0x80300000, 0x80E01000, 0x80E00000, 640 * 480 * 2, 0x80D00000
UP, DOWN, A, B, HOME, ONE, TWO = 0x800, 0x400, 8, 4, 0x80, 2, 1
# Verify the conventional DOL section bounds and disjoint load ranges.
for i in range(18):
    if not h[36 + i]:
        continue
    assert h[i] + h[36 + i] <= len(raw)
    for j in range(i):
        if h[36 + j]:
            assert h[i + 18] >= h[j + 18] + h[j + 36] or h[j + 18] >= h[i + 18] + h[i + 36]


def run(name, schedule, frame=F709, external=None, failures=None, save=False):
    u = Uc(UC_ARCH_PPC, UC_MODE_PPC32 | UC_MODE_BIG_ENDIAN)
    u.mem_map(0x80000000, 0x1000000)
    u.mem_map(BASE, 0x1000)
    for o, a, n in zip(h[:18], h[18:36], h[36:54]):
        if n:
            u.mem_write(a, raw[o : o + n])
    u.reg_write(UC_PPC_REG_1, STACK)
    u.reg_write(UC_PPC_REG_LR, END)
    u.reg_write(UC_PPC_REG_MSR, u.reg_read(UC_PPC_REG_MSR) | 0x8000)
    u.mem_write(MODE, struct.pack(">IHHH", 2, 640, 480, 480))
    u.mem_write(FB - 8, b"GUARD123")
    u.mem_write(FB + BYTES, b"GUARD456")
    bus = Bus("normal", frame)
    bus.out = bus.prevout = 0x200
    bus.oe = bus.prevoe = 0xC320
    vi, scan, t = 0, -1, 0xFFFFA000
    captures, events, draws, ops, trace_views, color_frames = [], [], [], [], [], []
    active = None
    active_op = None
    mode = "startup"
    screens = {}
    external = external or {}
    failures = failures or {}

    def r(n):
        return u.reg_read(n)

    def ret(val=0):
        u.reg_write(UC_PPC_REG_3, val)
        u.reg_write(UC_PPC_REG_PC, r(UC_PPC_REG_LR))

    def rd(uc, access, ad, n, val, data):
        off = ad - BASE
        u.mem_write(
            ad, u32({0xC0: bus.out, 0xC4: bus.oe, 0xC8: bus.input(), 0x5A0: 0xCAFE0001}[off])
        )

    def wr(uc, access, ad, n, val, data):
        assert n == 4
        bus.update(ad - BASE, val)

    def hook(uc, addr, n, data):
        nonlocal vi, scan, t, active, active_op, mode
        if active and addr == active[1]:
            p, _, old, oldmsr, writes, initial, start_vi, start_scan = active
            sample = bytes(u.mem_read(p, 48))
            assert (bus.out, bus.oe) == old and r(UC_PPC_REG_MSR) == oldmsr
            assert len(bus.writes) == writes, ("read-only sample wrote data", start_scan)
            assert sample[4:7] == b"\0\x11\x11", (name, start_scan, sample.hex())
            assert sample[11:28] == initial and sample[28:45] == initial
            captures.append((start_scan, start_vi, sample))
            active = None
        if active_op and addr == active_op[1]:
            action, _, writes = active_op
            if action == 0:
                assert len(bus.writes) == writes
            active_op = None

        if addr == syms["__eabi"]:
            ret()  # CRT is deliberately outside this modeled main() test.
        elif addr == syms["sample_avi"]:
            active = (
                r(UC_PPC_REG_3),
                r(UC_PPC_REG_LR),
                (bus.out, bus.oe),
                r(UC_PPC_REG_MSR),
                len(bus.writes),
                bytes(bus.store),
                vi,
                scan,
            )
            events.append(f"S{len(captures)}")
        elif addr == syms["read_ticks"]:
            ret(t & 0xFFFFFFFF)
        elif addr == syms["delay_us"]:
            t += r(UC_PPC_REG_3) * 61
            ret()
        elif addr == syms["VIDEO_Init"]:
            events.append("INIT")
            bus.out = bus.prevout = 0x8200
            bus.oe = bus.prevoe = 0xC320
            ret()
        elif addr == syms["VIDEO_Configure"]:
            events.append("CONFIG")
            ret()
        elif addr == syms["VIDEO_WaitVSync"]:
            vi += 1
            t += 1012500
            ret()
        elif addr == syms["WPAD_Init"]:
            events.append("WPAD")
            ret()
        elif addr == syms["VIDEO_GetPreferredMode"]:
            ret(MODE)
        elif addr == syms["SYS_AllocateFramebuffer"]:
            ret(FB)
        elif addr == syms["VIDEO_GetFrameBufferSize"]:
            ret(BYTES)
        elif addr == syms["SYS_MainLoop"]:
            ret(1 if scan <= max(schedule) + 15 else 0)
        elif addr == syms["WPAD_ScanPads"]:
            scan += 1
            if scan in external:
                bus.store[:] = external[scan]
            if scan in failures:
                bus.scenario = failures[scan]
            ret()
        elif addr == syms["WPAD_Probe"]:
            ret(0 if r(UC_PPC_REG_3) == 0 else 0xFFFFFFFF)
        elif addr in (syms["WPAD_ButtonsDown"], syms["WPAD_ButtonsHeld"]):
            ret(schedule.get(scan, 0) if r(UC_PPC_REG_3) == 0 else 0)
        elif addr == syms["menu"]:
            mode = "menu"
        elif addr == syms["trace_show"]:
            live, count = r(UC_PPC_REG_6), r(UC_PPC_REG_5)
            assert count in range(1, 7)
            mode = "live" if live else "startup"
            data = [bytes(u.mem_read(r(UC_PPC_REG_4) + 48 * i, 48)) for i in range(count)]
            if not live:
                assert data == [d[2] for d in captures[:count]], ("startup trace mutated", scan)
            trace_views.append((scan, bool(live), count, data))
        elif addr == syms["show"]:
            mode = "native"
        elif addr == syms["draw"]:
            mode = "visual"
        elif addr == syms["operate"]:
            action = r(UC_PPC_REG_4)
            ops.append((scan, action))
            active_op = (action, r(UC_PPC_REG_LR), len(bus.writes))
        elif addr == syms["PPCDCacheFlushAsync"]:
            assert r(UC_PPC_REG_3) == FB and r(UC_PPC_REG_4) == BYTES
            pixels = bytes(u.mem_read(FB, BYTES))
            assert pixels.count(bytes.fromhex("e680e680")) > 5
            draws.append((mode, scan))
            screens.setdefault(mode, []).append(pixels)
            if mode == "visual":
                color_frames.append((scan, bytes(bus.store), pixels))
            ret()
        elif addr in {
            syms[x] for x in ("VIDEO_SetNextFramebuffer", "VIDEO_SetBlack", "VIDEO_Flush")
        }:
            ret()

    u.hook_add(UC_HOOK_MEM_READ, rd, begin=BASE, end=BASE + 0xFFF)
    u.hook_add(UC_HOOK_MEM_WRITE, wr, begin=BASE, end=BASE + 0xFFF)
    u.hook_add(UC_HOOK_CODE, hook)
    u.emu_start(syms["main"], END, count=120_000_000)
    assert r(UC_PPC_REG_PC) == END, (name, hex(r(UC_PPC_REG_PC)), scan, draws[-8:])
    assert scan == max(schedule), (name, "did not exit at HOME", scan)
    assert events[:9] == ["S0", "INIT", "S1", "CONFIG", "S2", "S3", "WPAD", "S4", "S5"]
    assert events.count("INIT") == events.count("CONFIG") == 1
    assert all(c[2][11:28] == frame for c in captures[:6])
    assert [c[1] for c in captures[:6]] == [0, 0, 0, 2, 32, 300]
    assert captures[0][2][7:11] == bytes((0, 0, 3, 3))
    assert captures[1][2][7:11] == bytes((2, 2, 3, 3))
    assert not bus.errors
    assert u.mem_read(FB - 8, 8) == b"GUARD123" and u.mem_read(FB + BYTES, 8) == b"GUARD456"
    if save:
        for label, images in screens.items():
            Path(label + ".yuyv").write_bytes(images[-1])
    print(
        name,
        "OK; samples",
        len(captures),
        "native ops",
        ops,
        "encoder data writes",
        len(bus.writes),
        "exit scan",
        scan,
        flush=True,
    )
    return captures, ops, bus, trace_views, color_frames, draws


# Real Wii Remote input. The first visit is startup-only. 2 starts a live
# capture, A refreshes it, 1 cancels without changing the saved startup data.
schedule = {
    6: A,
    14: TWO,
    320: A,
    326: ONE,
    333: B,
    340: DOWN,
    342: A,
    350: A,
    352: ONE,
    654: B,
    662: UP,
    664: A,
    970: ONE,
    973: TWO,
    976: A,
    984: B,
    992: DOWN,
    994: A,
    1002: TWO,
    1304: B,
    1312: DOWN,
    1314: A,
    1322: A,
    1324: ONE,
    1326: TWO,
    1328: B,
    1336: HOME,
}
captures, ops, bus, views, visual, draws = run("FULL", schedule, external={1322: F601}, save=False)
assert [action for _, action in ops] == [0, 0, 1, 0, 0, 2, 0], ops
assert [bytes(w) for w in bus.writes] == [F601, b"\xf9", b"\xdb", F709, b"\xf9", b"\xdb"]
assert [i for i, a in ops if a] == [352, 1002]
assert any(s == 664 and live and len(d) == 1 and d[0][11:28] == F601 for s, live, _, d in views)
assert any(
    960 <= s <= 970 and live and count == 6 and all(d[11:28] == F601 for d in data)
    for s, live, count, data in views
)
assert any(s == 970 and not live and count == 6 for s, live, count, _ in views)
assert any(s == 973 and live and count == 6 for s, live, count, _ in views)
assert len(visual) == 2 and visual[0][1] == F709 and visual[1][1] == F601
a, b = visual[0][2], visual[1][2]
# Fixed chart pixels, including swatches, must be identical across metadata reads.
chart = lambda p: p[(12 + 116) * 1280 : (12 + 282) * 1280]
assert chart(a) == chart(b) and a != b
print(
    "Startup trace immutable; automatic live refresh after native write; "
    "manual live refresh/cancel; external color chart refresh; "
    "fixed visual chart SHA256",
    hashlib.sha256(chart(a)).hexdigest(),
    flush=True,
)

# HOME must exit directly, even from within each tool.
for label, keys in [
    ("HOME_IN_TRACE", {6: A, 14: HOME}),
    ("HOME_IN_CONTROL", {6: DOWN, 8: A, 16: HOME}),
    ("HOME_IN_VISUAL", {6: DOWN, 8: DOWN, 10: A, 18: HOME}),
    ("HOME_DURING_LIVE", {6: A, 14: TWO, 24: HOME}),
    ("STARTUP_BT601", {6: HOME}),
    ("UNSUPPORTED_RGB_READ_ONLY", {6: DOWN, 8: A, 16: ONE, 18: TWO, 20: A, 22: HOME}),
    ("CLASSIC_CONTROLLER", {6: 0x40000000, 8: 0x00100000, 16: 0x08000000}),
]:
    fr = F480 if "RGB" in label else F601 if "BT601" in label else F709
    _, ops, bus, _, _, _ = run(label, keys, frame=fr)
    assert not bus.writes

# Detect encoder changes that were not caused by the app.
_, ops, bus, views, _, _ = run("EXTERNAL_CHANGE", {6: A, 14: HOME}, external={6: F601})
assert any(live and data[0][11:28] == F601 for _, live, _, data in views)
assert not bus.writes

# Classic X/Y can request updates, B leaves the tool, HOME ends the app.
_, ops, bus, _, _, _ = run(
    "CLASSIC_X_Y",
    {6: 0x40000000, 8: 0x00100000, 16: 0x00080000, 18: 0x00200000, 20: 0x00400000, 28: 0x08000000},
)
assert [a for _, a in ops if a] == [1, 2]
assert [bytes(w) for w in bus.writes] == [F601, b"\xf9", b"\xdb", F709, b"\xf9", b"\xdb"]

# An unsuccessful write locks new writes even after leaving and reopening.
_, ops, bus, _, _, _ = run(
    "FAILURE_WRITE_LOCK",
    {6: DOWN, 8: A, 16: ONE, 18: B, 26: A, 34: A, 36: TWO, 38: HOME},
    external={26: F709},
    failures={16: "partial", 26: "normal"},
)
assert [a for _, a in ops if a] == [1], ops
print("All navigation and encoder-write isolation checks passed.")
