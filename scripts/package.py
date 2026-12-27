#!/usr/bin/env python3
"""Package the built homebrew app; keep the Priiloader file separate."""
from pathlib import Path
import shutil
import struct
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
dol = ROOT / "build/boot.dol"
raw = dol.read_bytes()
header = struct.unpack_from(">57I", raw)
sections = [(o, a, n) for o, a, n in zip(header[:18], header[18:36], header[36:54]) if n]
assert sections and all(o >= 0x100 and o + n <= len(raw) for o, _, n in sections)
assert any(a <= header[56] < a + n for _, a, n in sections)
for i, (_, addr, size) in enumerate(sections):
    assert all(addr + size <= b or b + n <= addr for _, b, n in sections[:i])
icon = ROOT / "assets/icon.png"
assert icon.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
meta = ROOT / "assets/meta.xml"
assert ET.parse(meta).getroot().findtext("name") == "vWii Video Lab"

dist = ROOT / "dist"
dist.mkdir(exist_ok=True)
archive = dist / "vWii_Video_Lab.zip"
paths = {"boot.dol": dol, "icon.png": icon, "meta.xml": meta}
with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
    for name, path in paths.items():
        z.write(path, f"apps/vWiiVideoLab/{name}")
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    assert set(z.namelist()) == {f"apps/vWiiVideoLab/{name}" for name in paths}
    assert z.read("apps/vWiiVideoLab/boot.dol") == raw
shutil.copyfile(ROOT / "hacks_hash.ini", dist / "hacks_hash.ini")
print("Packaged:", archive.name, "and hacks_hash.ini")
