# 05 — Custom Firmware Roadmap & Hardware Safety Guide

This guide outlines the **three practical tiers** for developing custom firmware on the Roland Verselab MV-1 (`DD003`), ranked from lowest risk (ready today) to full OS replacement.

---

## Engineering Roadmap Overview

```mermaid
flowchart LR
    T1["Tier 1: Sound Banks\n(DD003_C0C + DD003_C1C)\nReady Today"] --> T2["Tier 2: CORE1 Sound Engine\n(DD003_C1A ARM Cortex-M)\nPlaintext + 577 RTTI Classes"]
    T2 --> T3["Tier 3: Custom CORE0 OS\n(DD003_C0A UI / Sequencer)\nKeeps Stock CORE1 via IPC"]

    T1_D["Custom Tones & Drum Kits\nHidden VA / SuperSAW / CrossMod\nSPF/WPF Wave Edits"] --- T1
    T2_D["MIDI/SysEx Hooks for 3,220 Params\nCustom DSP / Vocal / Looper Patches\nCEZUtilConsole Activation"] --- T2
    T3_D["Requires Hardware PCB Research\nQSPI Flash Backup + UART/JTAG/SWD\nDrives ZEN-Core Over CORE Box"] --- T3
```

---

## Tier 1 — Custom Preset, Kit & Wave-Map Firmware (`DD003_C0C` + `DD003_C1C`)
**Difficulty: Low | Status: Ready to build now**

- **What you can build**:
  - Custom factory sound banks replacing stock presets in `DD003_C0C` (up to 8 MB total, ~1.5 MB currently free zero-fill space at the tail of `DD003_C0C_up.bin`).
  - Custom drum kits combining any of the 833 drum instruments (`inst_pcmx_cmn`, `inst_pcmx_rpg68`, `inst_pcmx_dd003`), custom per-key EQ, tuning, and mute groups.
  - Custom ZEN-Core (`PCM-EX`) synth patches utilizing **hidden VA / SuperSAW / CrossMod / VCF Filter Model parameters** that CORE1 supports natively even though CORE0's stock UI does not expose editors for them.
  - Custom multisample keymaps (`SPF`) and Wave ROM slice/loop edits (`WPF`) in `DD003_C1C`.
- **Workflow**:
  1. `python3 tools/mv1_fw_tool.py unpack mv1_sys_v182.zip ./work`
  2. Patch MUSE files in `./work/qspi/DD003_C0C/` or `./work/qspi/DD003_C1C/` (keeping record counts/indexes consistent with CORE0 expectations).
  3. `python3 tools/mv1_fw_tool.py repack ./work ./MV1_UPA_up.bin` (automatically updates all 16-bit QSPI checksums and outer CRC-32s).

---

## Tier 2 — Custom ZEN-Core Sound Engine Firmware (`DD003_C1A` / CORE1)
**Difficulty: Medium–High | Status: Fully open for reverse engineering & C/ASM patching**

- **Why CORE1 is ideal for homebrew**:
  - Both `idm1.bin` (`0x01100000`) and `sdram1.bin` (`0x61800000`) are **unencrypted ARM Cortex-M Thumb-2 binaries** with **577 RTTI classes**, intact vtables, and **~300 KB of free space** in `DD003_C1A_up.bin` (`0x49b6c` zero-filled tail).
- **What you can build**:
  - **MIDI / SysEx Deep Synth Controller**: Hook `CMIDIRx` (`0x01120433`) or `CUMDWRxPRMEdit` (`0x0110b5fd`) so standard MIDI CC / NRPN / SysEx sent over USB-MIDI or 5-pin MIDI DIN edits *any* of the 3,220 hidden ZEN-Core parameters (SuperSAW detune, VA oscillator, CrossMod, VCF type, MFX params, Vocal Processor) in real time.
  - **Custom DSP / Audio Routing**: Hook `CBmcDspMgr` (`0x61aac450`) or `CFSPDrv*` to unlock alternate DSP chains, tweak Vocal Processor / Looper behavior, or expose hidden MFX algorithms already compiled into CORE1.
  - **Enable `CEZUtilConsole`**: Trace how `Test Mode Request` (`CUMDWRxSysCmd`) or UART/IPC activates `CEZUtilConsole` (`0x61aae99c`) for live hardware diagnostics and voice/DSP probing.
- **Recommended Reverse Engineering Setup**:
  1. Load `idm1.bin` at `0x01100000` and `sdram1.bin` at `0x61800000` into **Ghidra** as `ARM:LE:32:Cortex`.
  2. Import symbols automatically from `python3 tools/mv1_core1_analyzer.py <c1a_dir> rtti --json`.
  3. Compile C/Thumb-2 code caves using `arm-none-eabi-gcc -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard` (or `cortex-m7`) and link at free SDRAM space (`0x61b78400`+).

---

## Tier 3 — Custom UI / Sequencer OS on CORE0 (`DD003_C0A`) Keeping Stock CORE1
**Difficulty: High | Status: Requires hardware inspection**

- **Key Architectural Advantage**:
  - You do **not** need to reverse-engineer the proprietary BMC DSP silicon or rewrite ZEN-Core. Because CORE1 is an independent ARM Cortex-M coprocessor driven over **`CORE Box` IPC (`0x4003c000`) + `UMDW`**, a custom OS on CORE0 can keep stock (or Tier 2) `DD003_C1A` running on CORE1 and treat it as a dedicated 128-voice ZEN-Core + 6-DSP + Vocal Processor hardware synth module.
- **Current Blocker & Required Hardware Steps**:
  - `DD003_C0A_up.bin` is encrypted at rest with a 64-bit ECB block cipher, and the CORE0 bootloader (`0x00000000`–`0x000bffff`) is not in the update package.
  - To proceed to Tier 3, physical hardware research on an MV-1 PCB is needed:
    1. Photograph the mainboard and identify the exact SoC/MCU markings, external SDRAM, Wave ROMs, and QSPI NOR flash chips.
    2. Locate unpopulated **UART**, **JTAG**, or **SWD** debug test pads on the PCB.
    3. Make a full external SPI flash backup (e.g. SOIC-8/WSON clip + `flashrom` / CH341A / Tigard) **before ever flashing any modified `MV1_UPA_up.bin`**.

---

## Pre-Flashing Safety Checklist (Preventing Permanent Bricks)

1. **Always verify checksums** with `tools/mv1_fw_tool.py inspect` before copying `MV1_UPA_up.bin` to an SD card.
2. **Never modify `DD003_C0A_up.bin`** without understanding the bootloader verification/decryption path — corrupting CORE0 can prevent the SD-card updater itself from running if update mode lives inside `App1_Main` rather than the bootloader.
3. **Keep a hardware QSPI flash dump** of your device before experimenting with `C1A` (CORE1) code patches so you can always restore factory flash externally if CORE1 hangs during the `CORE1 DSP Ready` handshake.
