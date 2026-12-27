# vWii Video Lab

HDMI colorimetry diagnostics and correction for the Wii U's vWii mode.

## Background

Wii video uses **BT.601 (Rec. 601)** color encoding.

- **480p:** The original BT.601 colorimetry is appropriate for SD video. On the tested Wii U, HDMI output is RGB and the AVI InfoFrame indicates BT.601. No BT.601-to-BT.709 conversion is needed, and the fix leaves 480p untouched.
- **720p and 1080p:** The Wii U selects BT.709 (Rec. 709) signaling for HD output. Our findings suggest that the original BT.601 YCbCr values are scaled without the corresponding color conversion to BT.709. A display interpreting those values as BT.709 can reproduce incorrect colors.

The fix corrects HDMI colorimetry signaling at 720p and 1080p without converting pixels, changing resolution, or altering the scaler.

The BT.601 correction has been confirmed working at both **720p and 1080p** on a European Wii U. At 1080p, the original signaling and the correction were also verified through encoder register readback, with a visible color change.

## Features

- **HDMI Trace** — Monitor HDMI encoder information.
- **Colorimetry Control** — Switch between BT.601 and BT.709.
- **Visual Color Test** — Visually identify potential colorimetry mismatches.

![vWii Video Lab](docs/images/preview.png)

*Framebuffers captured from the compiled application in a modeled environment.*

Colorimetry changes remain active after closing the application, until Wii Mode is exited or the encoder is reinitialized.

## Priiloader Fix

Automatically applies BT.601 to eligible 720p and 1080p HDMI output without launching vWii Video Lab.

The included `hacks_hash.ini` is based on the [upstream Priiloader hack list](https://github.com/DacoTaco/priiloader/blob/c565dab546a80b8eab570405f585510c76e4e617/src/priiloader/hacks_hash.ini) from December 7, 2026 (commit `c565dab`). All original hacks are preserved, with the vWii HDMI colorimetry fix added.

**Choose either the application for manual correction or the Priiloader fix for automatic correction. You do not need both.**

### Confirmed working (original European fix)

- Wii System Menu.
- USB Loader GX WUHB forwarder.
- Aroma boot menu — Wii Menu and Homebrew Channel.

Launching Priiloader directly from the Wii U Menu and then launching another application bypasses the fix. This is expected, as the patched System Menu is not executed.

Wii U Wii Virtual Console titles bypass Priiloader. Whether they exhibit the same colorimetry issue remains unverified.

## Installation

Download the latest release.

- **vWii Video Lab:** Extract the ZIP to the root of your SD card.
- **Priiloader:** Back up your existing `hacks_hash.ini`, copy the supplied file to `apps/priiloader/hacks_hash.ini` on your SD card and enable **Fix vWii HDMI Colorimetry**.

## Testers needed

The original correction has been confirmed on a European Wii U (System Menu 610) at 720p and 1080p. The exact refined multiregion release build still needs hardware verification.

Testers with the following consoles are welcome:

- **USA** — System Menu 609.
- **Japan** — System Menu 608.

Please report your region, System Menu version, output resolution, launch method and HDMI Trace results before and after enabling the fix.

## Building

Build with devkitPro using `make`. GitHub Actions builds the application ZIP and Priiloader INI automatically. See [Build instructions](docs/BUILD.md).

## Development and research

This project was developed with AI assistance, with testing performed on real hardware. The goal is for an experienced developer to review the code and implement the correction properly in official Priiloader or a fork.

See [Research](docs/RESEARCH.md) for the technical findings.

## Credits

GaryOderNichts, DacoTaco, the Priiloader contributors and the devkitPro team.
