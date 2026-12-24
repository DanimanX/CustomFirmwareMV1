# Roland Verselab MV-1 (`DD003`) — Firmware Reverse Engineering & Architecture Report

Target analyzed: `mv1_sys_v182.zip` (`MV1_UPA_up.bin`, System Program **v1.82**, Build **0088**).

---

## 1. Update Package & Container Format

1. **`mv1_sys_v182.zip`** contains a single uncompressed file: **`MV1_UPA_up.bin`** (20,592,640 bytes).
2. **`MV1_UPA_up.bin`** is a standard **POSIX TAR archive** containing 4 partition images under `./_tmp/`:

| File | Size (bytes) | Role | Protection / Encoding | Outer Checksum |
|---|---:|---|---|---|
| `DD003_C0A_up.bin` | 3,810,704 (`0x3a2590`) | **CORE0 Application** (`App1_Main`: UI, Sequencer, SD/USB, Song Studio) | **Encrypted** (64-bit block cipher in ECB mode; 0x60-byte cleartext header) | IEEE CRC-32 (`0:-52`) |
| `DD003_C0C_up.bin` | 8,388,576 (`0x7fffe0`) | **CORE0 Content** (QSPI flash bank: 3,881 preset tones + 147 drum kits + drum insts) | **Plaintext** QSPI filesystem | IEEE CRC-32 (`0:-52`) |
| `DD003_C1A_up.bin` | 4,194,144 (`0x3fff60`) | **CORE1 Application** (ZEN-Core / BMC sound engine: `idm1.bin` + `sdram1.bin`) | **Plaintext** QSPI filesystem (unencrypted ARM Cortex-M machine code) | IEEE CRC-32 (`0:-52`) |
| `DD003_C1C_up.bin` | 4,194,144 (`0x3fff60`) | **CORE1 Content** (Wave ROM info, SPF/WPF wave & sample tables, metronome) | **Plaintext** QSPI filesystem | IEEE CRC-32 (`0:-52`) |

### Outer Image Footer (Last 52 Bytes of Every `*_up.bin`)
- Offset `-52 .. -48`: **Little-endian IEEE 802.3 CRC-32** computed over bytes `0 .. len-52`.
- Offset `-48 .. end`: 48-byte ASCII trailer:
  - `Roland DD003_C0AVER.1.82BLD.0088Commit:884a4e71f`
  - `Roland DD003_C0CVER.1.82BLD.0088Commit:884a4e71f`
  - `Roland DD003_C1AVER.1.82BLD.0088Commit:9b80e-mod`
  - `Roland DD003_C1CVER.1.82BLD.0088Commit:9b80e2191`

No asymmetric cryptographic signature (RSA/ECDSA) is present in the outer TAR or in the 4 partition footers; integrity is verified by CRC-32 plus the internal QSPI checksums.

### Internal `QSPI` Filesystem Format (`C0C`, `C1A`, `C1C`)
- `0x00`: `uint32` image payload size (`len - 0x30`)
- `0x20`: Magic `"QSPI"` (`51 53 50 49`)
- `0x24`: `uint32` `0x20` (header/table offset)
- `0x28`: `uint32` `0x20` (entry size = 32 bytes)
- `0x2c`: `uint32` `entry_count`
- `0x30 + i*32`: Directory entry:
  - `+0x00` (16 B): Null-padded ASCII filename (truncated to 16 chars)
  - `+0x10` (`uint32`): File offset relative to `0x20` (4 KB aligned)
  - `+0x14` (`uint32`): File size in bytes
  - `+0x18` (`uint32`): **16-bit checksum** = sum of little-endian `uint16` words of the file data (zero-padded by 1 byte if odd length) modulo `0x10000` (verified 36/36 entries across `C0C`, `C1A`, `C1C`).
  - `+0x1c` (`uint32`): `0`

---

## 2. Dual-Core Hardware Architecture (`RolandVDN_BMC` / `ESC11`)

The MV-1 (`DD003`) shares its core platform with the **MC-707 / MC-101 (`RPG68`)** and **AX-Edge (`KY022`)**, built around Roland's proprietary **BMC (Behavior Modeling Core)** custom SoC (`RolandVDN_BMC`, DSP lineage `ESC11`):

```
                    +-------------------------------------------+
                    |         Roland BMC SoC (DD003)            |
                    |                                           |
  UI / Pads / LCD   |  +-------------+        +--------------+  |
  SD / USB / MIDI <-+->|    CORE0    |<======>|    CORE1     |  |
  Sequencer / Song  |  | (App1_Main) | CORE   | ARM Cortex-M |  |
                    |  | 0x60000000  |  Box   | IDM:0x0110.. |  |
                    |  +-------------+ (IPC/  | SDR:0x6180.. |  |
                    |                  UMDW)  +------+-------+  |
                    |                                |          |
                    |        +-----------------------+-------+  |
                    |        v                               v  |
                    |  +----------+   +---+   +---+   +---+     |
                    |  | Renderer |-->|DSP|-->|DSP|-->|DSP|     |
                    |  | (WaveROM |   | 0 |   | 2 |   | 4 |     |
                    |  |  + User  |   +---+   +---+   +---+     |
                    |  | Samples) |   +---+   +---+   +---+     |
                    |  |          |   |DSP|   |DSP|   |DSP|->L/R|
                    |  +----------+   | 1 |   | 3 |   | 5 |     |
                    |        ^        +---+   +---+   +---+     |
                    |        |              |                   |
                    |  [Wave ROMs]       [ERAM]  [PDMAC / MDSP] |
                    +-------------------------------------------+
```

---

## 3. CORE1 (`DD003_C1A_up.bin`) — Plaintext ZEN-Core / BMC Firmware

CORE1 is **100% unencrypted** ARM Thumb-2 code compiled with **ARM Compiler 5 (`armcc` / `armlink`)** with C++ RTTI intact (**583 C++ classes** discovered).

### Memory Map (Derived from Vector Table & Scatter-Load Table)
| Region | Address Range | Contents |
|---|---|---|
| **IDM / ITCM** (`idm1.bin`) | `0x01100000` – `0x0113c188` (246 KB) | Cortex-M vector table (`Reset_Handler=0x01100dd5`), time-critical DSP/Renderer/BMC drivers (`CBmcDspMgr`), RTOS hooks |
| **Internal SRAM** | `0x20000000` – `0x200a8ad4` (~675 KB) | `.data` (`0x20080000`), `.bss` (`0x200853b8`), Initial MSP (`0x200a81d8`) |
| **IPC / Peripheral SRAM** | `0x40048000` (`0x250` bytes zero-init) | Shared peripheral/IPC control block |
| **SoC / BMC MMIO** | `0x40000000`+, `0x68000000`+, `0x80000000`+ | BMC registers, DSP/Renderer control, Wave Bus, PDMAC, QSPI |
| **CORE0 SDRAM** | `0x60000000` – `0x617fffff` (24 MB) | CORE0 application code & RAM |
| **CORE1 SDRAM** (`sdram1.bin`) | `0x61800000` – `0x61ffffff` (8 MB) | Code + RO data (`0x61800000`–`0x61b783a0`), runtime heap/data (`0x61c00000`–`0x61fffffc`) |
| **Cortex-M SCS** | `0xe0000000`+, `0xe0043000` | NVIC, SysTick, SCB, FPU/MPU/Trace |

### Key Subsystems Inside CORE1
- **Hardware Init**: `CORE1_BMCSetup()`, `BMCHardwareCheck()`, `BMCInitWaveBus()`, `BMCInitERAM()`, `BMCInitDAC()`, `BMCInitUDL()`.
- **DSP Pipeline**: 6 main DSP units (`DSP0`–`DSP5`, driven by `CFSPDrv01`, `CFSPDrv23`, `CFSPDrv45`) + `MDSP` (`CFSPDrvM`) + hardware **Renderer** (`Rend`) + **PDMAC** (DMA with LLI chains).
- **Audio & Synth Engine (`MUSE` / `EZ-SND`)**:
  - **ZEN-Core / PCM-EX / PCMX / PCMR** synth & drum voices (`CASGNPartPCMEX`, `CASGNPartPCMRhythm`, `CVoicePCMRhythmUSam`).
  - **User Samples**: Directly supported in CORE1 (`User Sample Info`, `CEZUtilUserSamplePrm`).
  - **Vocal Processor**: `System Vocal Processor`, `System Vocal Take Bus`, `System Vocal User Scale`, `Vocal Total`, `Vocal Dyna`, `Vocal Vefx` (`ez_udsp_vocal*.cpp`).
  - **Looper**: `System Looper` (`CEZSNDTonePrmLPR`, `CMUSE_PrmStmLPR`).
  - **Effects Library**: **95 MFX types** (190 `CMfx*` classes), **128 FSP DSP modules**, **8 Reverb types** (incl. `SRV2000`, `SRV2000_NONLINEAR`), **10 Chorus/Delay types** (`CE1`, `JU106`, `SDD320`, multi-tap delays), Master/Track/Rhythm Compressors & EQs.
- **IPC (`CORE Box` & `UMDW`)**:
  - Low-level driver: `CPIPCDev` / `CPIPCDrv` (vtable @ `0x61ab21f8`), bidirectional mailboxes `CORE0 -> CORE1 (Down)` and `CORE0 <- CORE1 (Up)`.
  - High-level protocol: `UMDW` (`CUMDWRx`, `CUMDWTx`, `CUMDWRxSysCmd`, `CUMDWRxPRMEdit`, `CMIDIToUMDW`) carrying MIDI (`NoteOn/Off`, `CC`, `PC`, `PitchBend`, `SysEx`), `RXDT` parameter edits, `Block Edit`, Mute sequences, DSP level monitor, and Test Mode requests.
- **Built-in Debug Console (`CEZUtilConsole`, vtable @ `0x61aae99c`)**:
  - Full interactive engineering menu (`EZ-Console`): `Version`, `Voice Monitor`, `DSP Int`, `DSP Param`, `SND Param`, `CORE Box`, `QSPI DUMP`, `Renderer`, `User Sample Info`, `WAVE DUMP`, `DSP Probe`, `Renderer Linear PCM THRU`, `ESC11 TRUNCATE`.

---

## 4. CORE0 (`DD003_C0A_up.bin`) — Findings & Limitations

- Cleartext 96-byte (`0x60`) header:
  - Name: `App1_Main`, Version tag: `0.010001`
  - Flash offsets: `0x000c0040` (header) / `0x000c0060` (payload) — bootloader resides in `0x00000000`–`0x000bffff` (768 KB)
  - Payload size: `0x003a24f0` (3,810,544 bytes)
  - Load/Entry address: `0x60000000` (SDRAM)
  - Header fields at `0x50`–`0x57`: `0xbda15c9b`, `0xb6020001`
- Payload (`0x60`..`0x3a2550`):
  - High entropy (`~7.99` in code blocks, `6.45`–`7.12` in sparse data blocks).
  - Strong 8-byte block repetition (`6b4c9a852c732831` appears **36,987 times**, including trailing zero-padding), confirming a **64-bit block cipher in ECB mode**.
  - Because the CORE0 bootloader is **not** part of the update package, `DD003_C0A_up.bin` cannot be statically disassembled from this zip alone.

---

## 5. Data Partitions (`DD003_C0C` & `DD003_C1C`) — 100% Open & Modifiable

All preset banks and wave/sample metadata tables use a uniform cleartext 16-byte header (`uint16 type`, `uint16 subtype`, `uint32 hdr_size=0x10`, `uint32 data_size`, `uint32 format_ver`):
- **`DD003_C0C` (8 MB)**: 18 files — `tone_pcmx_cmn`, `tone_pcmEx_ky022`, `tone_pcmEx_rpg68`, `tone_pcmEx_slgnd`, `tone_pcmEx_snsyn`, `tone_pcmEx_i5080`, `tn_pcmEx_dd003_0..4`, `kit_pcmx_*`, `inst_pcmx_*`, `qspi_ver_def.h`. Total: **3,881 tones** and **147 kits**.
- **`DD003_C1C` (4 MB)**: 16 files — `wromInfo_KY022.bin`, `spf_muse_*.bin`, `wpf_muse_*.bin`, `metronome.bin`, `tone_pcmx_test.bin`, `kit/inst_pcmx_metro.bin`.
- Since both the outer `CRC-32` and the inner `QSPI` `uint16` checksums are completely understood, `C0C`, `C1C`, and `C1A` can be cleanly unpacked, modified, and repacked into a structurally valid `MV1_UPA_up.bin` TAR image.

---

## 6. Custom Firmware Feasibility & Engineering Roadmap

| Approach | What You Can Achieve | Requirements / Blockers |
|---|---|---|
| **Level 1: Content & Preset Custom Firmware (`C0C` + `C1C`)** | Replace/inject custom ZEN-Core tones, drum kits, metronome sounds, sample/wave mappings (`SPF`/`WPF`), and unlock/swap tones from `KY022`/`RPG68`/`i5080`/`snsyn` banks. | **Ready now** — only needs a Python unpacker/repacker (QSPI + CRC-32 + TAR). Zero bootloader/encryption barriers. |
| **Level 2: CORE1 Sound Engine Custom Firmware (`C1A`)** | Patch or extend the ZEN-Core / BMC engine directly in ARM Cortex-M code: custom DSP routing, new/modified MFX parameters, custom MIDI/SysEx (`UMDW`/`RXDT`) hooks, vocal processor tweaks, custom synthesis/FX behavior, or enabling `CEZUtilConsole` diagnostics. | **Feasible now** — `idm1.bin` and `sdram1.bin` are completely unencrypted with RTTI and exact load addresses (`0x01100000` and `0x61800000`). Requires disassembling CORE1 (e.g. Ghidra/radare2) and careful hardware recovery plan (SPI flash backup/clip) before flashing. |
| **Level 3: Full Custom UI / Sequencer OS (CORE0 `C0A`)** | Replace or modify the Verselab MV-1 UI, sequencer, song workflow, pads, display, and SD/USB stack while **keeping stock CORE1 (`DD003_C1A`) intact** as a black-box ZEN-Core synthesizer coprocessor driven over `CORE Box` / `UMDW` IPC! | **Blocked by `C0A` bootloader/encryption** from static files alone. To run custom code on CORE0, you need hardware-level access (inspecting the MV-1 PCB for JTAG/SWD/UART headers and QSPI flash chips) to understand CORE0's CPU architecture, peripheral map, and boot process. |
