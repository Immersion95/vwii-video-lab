#!/usr/bin/env python3
"""Rebuild the regional hack without Nintendo firmware or console keys.
Exact hook locations were checked against the three original menus during research.
Public tests use synthetic hook signatures, not complete system menus.
"""

import argparse
import hashlib
import re
import struct
from pathlib import Path
from dataclasses import dataclass, field
from typing import NamedTuple
from elftools.elf.elffile import ELFFile
from capstone import Cs, CS_ARCH_PPC, CS_MODE_32, CS_MODE_BIG_ENDIAN

# Do not allow generation with the safety assertions disabled.
if not __debug__:
    raise RuntimeError("Run generation and validation without Python -O.")


class Region(NamedTuple):
    name: str
    hook: int
    original_wait: int
    signature_hex: str


BASE = 0x812FD000
TAIL = 0x5C
TITLE = "Fix vWii HDMI Colorimetry"
MASTER = "vwii-bt601"
# Verified from the original three title boot contents and matched TMDs.
REGIONS = {
    608: Region("Japan", 0x8137A8C4, 0x815671BC, "481ec8f93861008848227d4d800daa18"),
    609: Region("USA", 0x8137B410, 0x8153E27C, "481c2e6d38610088481fe2c1800da9d8"),
    610: Region("Europe", 0x8137B4B8, 0x8153E378, "481c2ec138610088481fe315800da9d8"),
}


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def branch(src, dst, link=False):
    disp = dst - src
    assert disp % 4 == 0 and -(1 << 25) <= disp < (1 << 25)
    return struct.pack(">I", 0x48000000 | (disp & 0x03FFFFFC) | int(link))


def overlap(a, n, b, m):
    return a < b + m and b < a + n


def read_payload(compiled, v):
    with (compiled / f"payload_{v}.elf").open("rb") as f:
        e = ELFFile(f)
        section = e.get_section_by_name(".payload")
        code = section.data()
        syms = {s.name: s["st_value"] for s in e.get_section_by_name(".symtab").iter_symbols()}
        assert section["sh_addr"] == BASE and syms["tail_branch"] == BASE + TAIL
        assert e["e_entry"] == BASE and TAIL + 4 < len(code) <= 0x1000
        assert len(code) % 4 == 0
        assert not any(s["sh_type"] in ("SHT_REL", "SHT_RELA") for s in e.iter_sections())
        assert not any(
            s["st_shndx"] == "SHN_UNDEF" and s.name
            for s in e.get_section_by_name(".symtab").iter_symbols()
        )
    assert code[TAIL : TAIL + 4] == branch(BASE + TAIL, REGIONS[v].original_wait)
    d = Cs(CS_ARCH_PPC, CS_MODE_32 | CS_MODE_BIG_ENDIAN)
    ins = list(d.disasm(code, BASE))
    assert len(ins) * 4 == len(code)
    assert not any(i.mnemonic.startswith(("f", "ps_", "lf", "stf")) for i in ins)
    return code


@dataclass
class Patch:
    offset: int | None = None
    pattern: bytes | None = None
    data: bytearray = field(default_factory=bytearray)


@dataclass
class Hack:
    name: str
    minimum: int = 0
    maximum: int = 0
    master: str = ""
    require: str = ""
    patches: list = field(default_factory=list)


def parse_bytes(value):
    return bytes.fromhex("".join(x.strip()[2:] for x in value.split(",")))


def parse_ini(text):
    hacks = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            assert line.endswith("]")
            hacks.append(Hack(line[1:-1]))
            continue
        key, value = line.split("=", 1)
        h = hacks[-1]
        if key == "minversion":
            h.minimum = int(value)
        elif key == "maxversion":
            h.maximum = int(value)
        elif key == "master":
            h.master = value
        elif key == "require":
            h.require = value
        elif key == "offset":
            h.patches.append(Patch(offset=int(value, 16)))
        elif key == "hash":
            h.patches.append(Patch(pattern=parse_bytes(value)))
        elif key == "patch":
            h.patches[-1].data.extend(parse_bytes(value))
        elif key != "amount":
            raise ValueError(f"Unexpected INI field: {key}")
    return hacks


def select(hacks, version, name):
    eligible = [h for h in hacks if h.minimum <= version <= h.maximum]
    sub = [h for h in eligible if not h.master and h.name == name]
    if not sub:
        return []
    assert len(sub) == 1
    if not sub[0].require:
        return sub
    masters = [h for h in eligible if h.master == sub[0].require]
    assert len(masters) == 1
    return [h for h in eligible if h is sub[0] or h is masters[0]]


def simulate(menu, hacks):
    """Match the supplied Priiloader's hash loop and deferred offset list."""
    patched = bytearray(menu)
    offsets = []
    for h in hacks:
        start = 0
        for p in h.patches:
            if p.offset is not None:
                offsets.append((p.offset, bytes(p.data)))
                continue
            start = patched.find(p.pattern, start)
            # Our own hash must resolve; never permit a silent partial injection.
            assert start >= 0, (h.name, p.pattern.hex())
            patched[start : start + len(p.data)] = p.data
    return bytes(patched), offsets


def words(data):
    assert len(data) % 4 == 0
    return ",".join("0x" + data[i : i + 4].hex() for i in range(0, len(data), 4))


def patch_lines(data):
    # Moderate line lengths and no empty lines, as used in stock INI.
    return ["patch=" + words(data[i : i + 128]) for i in range(0, len(data), 128)]


def generate(stock_path, compiled, out):
    stock = stock_path.read_bytes().replace(b"\r\n", b"\n")
    stock_hacks = parse_ini(stock.decode())
    payload = {v: read_payload(compiled, v) for v in REGIONS}
    common = payload[610]
    assert all(
        p[:TAIL] == common[:TAIL] and p[TAIL + 4 :] == common[TAIL + 4 :] for p in payload.values()
    )
    lines = (
        [
            f"[{TITLE} - Master]",
            "maxversion=610",
            "minversion=608",
            "amount=2",
            f"master={MASTER}",
            f"offset=0x{BASE:08x}",
        ]
        + patch_lines(common[:TAIL])
        + [f"offset=0x{BASE+TAIL+4:08x}"]
        + patch_lines(common[TAIL + 4 :])
    )
    for v, region in REGIONS.items():
        hook = region.hook
        sig = region.signature_hex
        lines += [
            f"[{TITLE}]",
            f"# vWii 5.2.0 {region.name}",
            f"maxversion={v}",
            f"minversion={v}",
            "amount=2",
            f"require={MASTER}",
            "hash=" + words(bytes.fromhex(sig)),
            "patch=" + words(branch(hook, BASE, True)),
            f"offset=0x{BASE+TAIL:08x}",
            "patch=" + words(payload[v][TAIL : TAIL + 4]),
        ]
    ini = "\n".join(lines) + "\n"
    full = stock.rstrip(b"\r\n") + b"\n" + ini.encode()
    assert max(map(len, ini.splitlines())) < 8192 and all(ini.splitlines())
    hacks = parse_ini(full.decode())
    for v in (512, 513, 514, 518, 607, 611, 4609, 4610):
        assert not select(hacks, v, TITLE)
    for v in REGIONS:
        region = REGIONS[v]
        hook, wait = region.hook, region.original_wait
        signature = bytes.fromhex(region.signature_hex)
        assert signature[:4] == branch(hook, wait, True)
        selected = select(hacks, v, TITLE)
        assert len(selected) == 2
        patched, offsets = simulate(signature, selected)
        assert patched == branch(hook, BASE, True) + signature[4:]
        for hack in stock_hacks:
            if hack.minimum <= v <= hack.maximum:
                for patch in hack.patches:
                    if patch.offset is not None:
                        assert not overlap(BASE, len(common), patch.offset, len(patch.data))
                        assert not overlap(hook, 4, patch.offset, len(patch.data))
        rebuilt = bytearray(len(common))
        seen = set()
        for a, b in offsets:
            assert BASE <= a and a + len(b) <= BASE + len(common)
            rel = a - BASE
            indexes = set(range(rel, rel + len(b)))
            assert not seen & indexes
            seen |= indexes
            rebuilt[rel : rel + len(b)] = b
        assert len(seen) == len(common) and rebuilt == payload[v]
        # Simulate the Wiimmfi master/region offset writes together, disjoint
        # and in either order. This models byte-level coexistence, not runtime.
        wifi = select(hacks, v, "Wiimmfi Patch v4")
        assert len(wifi) == 2
        wifi_offsets = [(p.offset, bytes(p.data)) for h in wifi for p in h.patches if p.offset is not None]
        assert all(not overlap(a, len(b), c, len(d)) for a, b in offsets for c, d in wifi_offsets)
        print(
            f"{v}: master/sub-hack reconstruction exact, tail target 0x{wait:08x}, payload SHA256 {sha256(rebuilt)}; Wiimmfi offset ranges disjoint."
        )
    out.mkdir(parents=True, exist_ok=True)
    (out / "BT601_only.ini").write_text(ini)
    (out / "hacks_hash.ini").write_bytes(full)
    for v, payload_bytes in payload.items():
        (compiled / f"payload_{v}.bin").write_bytes(payload_bytes)
    print(
        f"PASS: common payload {len(common)} bytes, INI fragment {len(ini.encode())} bytes, 3 exact-version sub-hacks."
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compiled", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--check", action="store_true", help="compare with the committed files")
    args = p.parse_args()
    root = Path(__file__).resolve().parent
    generate(root / "upstream/hacks_hash.ini", args.compiled, args.out)
    if args.check:
        for name, expected in (("hacks_hash.ini", root.parent / "hacks_hash.ini"),
                               ("BT601_only.ini", root / "BT601_only.ini")):
            assert (args.out / name).read_bytes() == expected.read_bytes(), name
        print("PASS: generated INI files match the committed versions.")
