# Build and validation

## Wii application

Install devkitPro's Wii development toolchain (devkitPPC, libogc and Wii tools), or use the pinned official Docker image in the GitHub Actions workflow.

```sh
make -j2
make package
```

The application is built directly from C sources. No copied runtime DOL, precompiled library from this project, or Nintendo firmware is needed. The output is `build/boot.dol`; packaging creates `dist/vWii_Video_Lab.zip` and `dist/hacks_hash.ini`.

## Priiloader

From the repository root, on Linux:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export ZIG="$(.venv/bin/python -c 'from pathlib import Path; import ziglang; print(Path(ziglang.__path__[0]) / "zig")')"
bash priiloader/source/build.sh "$PWD/build/priiloader"
.venv/bin/python priiloader/generate_ini.py build/priiloader build/generated --check
for version in 608 609 610; do
    .venv/bin/python priiloader/test_payload.py build/priiloader build/generated/hacks_hash.ini "$version"
done
```

The generator reconstructs the committed full INI and the standalone upstream contribution (`priiloader/BT601_only.ini`) from the regional hook signatures and compiled payload. The stock hacks are preserved. When intentionally editing the payload, review the regenerated files and update both committed INIs. Never combine earlier experimental variants.

The CI tests check the actual compiled payload against a synthetic regional hook and simulated encoder, including successful updates, timeouts, NACKs and restoration of GPIO and processor state. They also test native register operations, fixed chart, renderer bounds, and the navigation and trace-refresh behavior of the compiled application. Private research previously checked the actual three regional menus; those firmware files are deliberately excluded.

These are modeled tests, not independent HDMI measurements or real-console boot tests.

## Continuous integration

The Build workflow runs on pushes to main, pull requests, version tags, and manual dispatch. Successful runs expose a `release-assets` artifact containing the two release files. It does not publish releases automatically.
