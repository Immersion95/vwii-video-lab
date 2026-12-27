# vWii HDMI colorimetry research

This document records the findings behind vWii Video Lab and the Priiloader fix. The investigation and implementation were developed with AI assistance; the observations below distinguish real console tests from hypotheses and untested changes.

## 1. Observed issue

Wii video uses SD BT.601 (Rec. 601) color encoding. The Wii U's original HDMI mode selection uses BT.709 (Rec. 709) signaling for 720p and 1080p. The encoder register readback at 1080p confirms this signaling. The working hypothesis is that HD output scales the original BT.601 YCbCr values without converting them to the BT.709 matrix, causing displays that honor the HDMI metadata to decode the colors incorrectly.

The project maintainer has confirmed that the BT.601 correction works on a European Wii U at **both 720p and 1080p**. The 720p functional result is confirmed by the maintainer; the detailed register captures below are from 1080p and 480p.

The following register data was read on a European Wii U, System Menu 610:

| Mode | AVI InfoFrame (first 9 bytes, hexadecimal) | Colorimetry | Format |
| --- | --- | --- | --- |
| 1080p, original | `82 02 0D 87 30 A8 00 10 00` | BT.709 | YCbCr 4:2:2 |
| 1080p, corrected | `82 02 0D C7 30 68 00 10 00` | BT.601 | YCbCr 4:2:2 |
| 480p | `82 02 0D F4 10 68 00 03 00` | BT.601 indication | RGB |

At 480p, BT.601 is appropriate for the original SD video. The tested HDMI output is RGB, with BT.601 indicated in the AVI InfoFrame. No conversion from BT.601 to BT.709 is required, and the 480p output does not need the HDMI YCbCr signaling correction. Both the application and the automatic fix leave 480p untouched.

The correction targets 720p and 1080p (50/60 Hz) YCbCr 4:2:2 or 4:4:4 output. RGB and unsupported modes are left unchanged.

These values are HDMI encoder register readbacks, not measurements captured independently on the HDMI wire. A visual change was observed after applying the native update. The exact upstream color conversion pipeline and display interpretation have not been independently proven.

## 2. Native correction

Changing the AVI colorimetry byte alone was insufficient to demonstrate the desired on-screen result. The successful native update preserves the existing packet and performs the encoder update sequence:

1. Read two matching, checksum-valid 17-byte AVI packets.
2. Change only the colorimetry bits of payload byte 2 and recalculate the packet checksum.
3. Write the updated AVI packet to register `0x10`.
4. Read register `0x04`, then write `0xF9`.
5. Read register `0x03`, then write its previous value with bit `0x40` set.
6. Read back the AVI packet to verify the change.

The AVI packet uses HDMI device address `0x72` for writes and `0x73` for reads (8-bit I2C notation). The code uses the native STOP-separated read protocol with ACK checks, bounded timeouts, open-drain GPIO handling and restoration of the original GPIO and interrupt state.

The register meanings beyond the observed update sequence are not fully documented. Avoid changing unrelated bits or introducing speculative writes.

The operation does not alter framebuffer pixels, convert colors in software, change output resolution or force RGB. It is not a scaling or input-lag fix.

## 3. Persistence

Real hardware tests showed that the updated AVI packet remained BT.601 after a five-second verification, closing and reopening the application, and a tested game launch and return.

The update applies to the current vWii session. If the HDMI encoder is reinitialized, including when leaving Wii Mode or restarting the console, the setting may reset.

## 4. Automatic application with Priiloader

The solution executes during the vWii System Menu startup, after GPIO setup and before the original video retrace wait. It applies the native update once and then resumes the original code.

The earlier European A and C variants were confirmed on physical hardware. The C variant was also confirmed when launching USB Loader GX from its Wii U WUHB forwarder and reading the AVI packet from the loader.

The following behavior was observed:

- Normal System Menu entry: the startup trace reports BT.601.
- USB Loader GX WUHB forwarder: the correction was present.
- Aroma boot menu selecting Wii Mode or Homebrew Channel: the correction was present.
- Explicitly opening Priiloader from the Wii U Menu and selecting a loader or HBC directly: the hack is bypassed.
- Explicitly opening Priiloader and then selecting System Menu: the hack applies.

The direct Priiloader route bypasses the patched menu and can therefore be useful for recovery. It is not a guarantee against every type of brick.

The application and automatic fix are independent. If the hack is enabled, opening vWii Video Lab is optional and is useful only for verification or manual control.

## 5. Wii U Virtual Console

The official [Priiloader FAQ](https://github.com/DacoTaco/priiloader/blob/master/docs/FAQ.md) confirms that Wii U Wii Virtual Console titles are not affected by its hacks.

This does not establish whether these titles suffer from the original colorimetry issue. That requires an independent test. A Wii U Wii VC title is distinct from a normal WUHB forwarder into vWii.

## 6. Regions and verification

The public candidate targets these exact vWii System Menu versions:

| Region | Version | Physical-console evidence |
| --- | --- | --- |
| Europe | 610 | Original correction confirmed at 720p and 1080p; earlier A/C variants verified |
| USA | 609 | Testers needed |
| Japan | 608 | Testers needed |

The refined shared multiregion payload has been checked against the three original menu versions and tested in a modeled PowerPC environment. The original C result on Europe does not itself prove the relocated/refined build on any region. The exact refined build still needs hardware confirmation.

The new application builds on the previously working startup-fixed version. Its new refinements have been tested in an emulator, not independently confirmed on a console at the time of writing.

## 7. Recommended test report

1. Record your region, System Menu version and output resolution.
2. With the correction disabled, use HDMI Trace to record the startup AVI data.
3. Enable the matching Priiloader fix, then start Wii Mode.
4. Launch Video Lab and read the startup AVI data without manually changing the colorimetry.
5. Report whether BT.601 is present and whether there is a visible difference.

Always keep a known working method to enter Priiloader. Disable and save any earlier experimental colorimetry fix before enabling a new one. Do not combine old and new variants.

## 8. Next steps

An experienced developer is invited to review the implementation and integrate the fix into official Priiloader or maintain a compatible fork. In particular, real console testing on all three supported menu versions is needed before treating the refined candidate as fully verified.

No system firmware dumps, private console keys or decrypted Nintendo firmware belong in the public repository.
