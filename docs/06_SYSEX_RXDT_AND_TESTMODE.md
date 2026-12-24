# 06 — CORE1 `UMDW` Protocol, `RXDT` Parameter Blocks, `Test Mode` & BMC DSP MMIO Map

This document details the exact opcodes, block IDs, and hardware register windows recovered by disassembling `CUMDWRxPRMEdit` (`idm1 0x0110b716`), `CUMDWRxSysCmd` (`idm1 0x0110be9f`), the UMDW packet logger (`sdram1 0x6181cf00`), and the BMC hardware descriptor table (`sdram1 0x6189ec40`).

---

## 1. `UMDW` Command & Parameter Dispatch Architecture

```mermaid
flowchart TD
    IN["Incoming CORE Box Mailbox Frame\n(CORE0 -> CORE1 via 0x4003c000)"] --> DISP{"UMDW Packet Type"}

    DISP -->|"MIDI Channel / SysEx"| MIDI["CMIDIRx (0x01120433)\nCMIDIToUMDW -> Voice Assign / MFX MIDI"]
    DISP -->|"PRMEdit (0x80..0xFF)"| PRM["CUMDWRxPRMEdit (0x0110b716)\n128-Entry Jump Table @ 0x0110b74c"]
    DISP -->|"SysCmd (0x0E..0xFE)"| SYS["CUMDWRxSysCmd (0x0110be9f)\nMute / DSP Ready / LevelMon / TestMode"]

    PRM -->|"0x80..0x9F"| SYS_BLK["System / Effects Blocks\nSC, SE, SV, SH, SF, RCMP, FFX, PART, PEQ, TCMP, SCMP, SEQ, SAAF, DBG"]
    PRM -->|"0xA0..0xA8"| PCMEX_BLK["ZEN-Core PCM-EX Tone Blocks\nPCMTC, PCMTX, PCMTP (+VA/SuperSAW), PENV, FENV, AENV, LFO, EQ"]
    PRM -->|"0xA9..0xB4"| RHY_BLK["Drum Kit & Vocal Blocks\nPCMRC, PCMRQ, PCMRP, PCMINST, VCLB, VCLP, VCLU"]
    PRM -->|"0xB5..0xBF"| EXT_BLK["PCMX, User Multisample & Looper\nPCMSC/X/P, MSMP_CMN/SPLT, LPR, GLT1/2, SLIM"]

    SYS -->|"0x60"| TEST["Test Mode Request -> CEZUtilConsole\nReply 0x61 ('Test Mode Reply')"]
    SYS -->|"0x11 / 0x12"| MUTE["Mute Off / Mute On Handshake\nReply 0x43 / 0x42"]
    SYS -->|"0xFE"| RESTART["Restart Sound Engine"]
```

---

## 2. Complete `CUMDWRxPRMEdit` Block ID Table (`0x80`–`0xFF`)

Disassembled directly from the 128-entry 32-bit jump table at `idm1 0x0110b74c`:
- **Packet header**: `[block_id (1 B)] [sub_index / part / partial (1 B)] [param_offset / flags (1 B)] [payload...]`
- **Bit 6 (`0x40`)** selects single-parameter edit (`0x80..0xBF`) vs. bulk/block edit (`0xC0..0xFF`).

| Edit ID | Bulk ID | C++ Handler Class | Target Subsystem |
|---:|---:|---|---|
| `0x80` | `0xC0` | `CMUSE_PrmStmSC` | System Common (`SoundMode`, `MasterTune`, `Master Level`, `Tempo`) |
| `0x81` | `0xC1` | `CMUSE_PrmStmSE` | System Setup / EQ |
| `0x82` | `0xC2` | `CMUSE_PrmStmSV` | System Reverb |
| `0x83` | `0xC3` | `CMUSE_PrmStmSH` | System Chorus |
| `0x84` | `0xC4` | `CMUSE_PrmStmSF` | System MFX |
| `0x85` | `0xC5` | `CMUSE_PrmStmRCMP` | Rhythm Compressor |
| `0x87` | `0xC7` | `CMUSE_PrmStmFFX` | Part MFX (`MFX Type 0..93` + 32 params) |
| `0x88` | `0xC8` | `CMUSE_PrmStmPART` | Part Common (Level, Pan, Cutoff/Reso/Attack/Decay/Release offsets, Scale Tune) |
| `0x89` | `0xC9` | `CMUSE_PrmStmPEQ` | Part 3-Band EQ |
| `0x8B` | `0xCB` | `CMUSE_PrmStmTCMP` | Track Compressor |
| `0x8E` | `0xCE` | `CMUSE_PrmStmSCMP` | System Master Compressor |
| `0x8F` | `0xCF` | `CMUSE_PrmStmSEQ` | System Master EQ |
| `0x9C` | `0xDC` | `CMUSE_PrmStmSAAF` | System Anti-Alias Filter |
| `0x9D` | `0xDD` | `CMUSE_PrmStmDBG` | System Debug |
| **`0xA0`** | **`0xE0`** | **`CMUSE_PrmStmPCMTC`** | **PCM-EX / ZEN-Core Tone Common** |
| **`0xA2`** | **`0xE2`** | **`CMUSE_PrmStmPCMTX`** | **PCM-EX Partial Mix Table (PMT)** |
| **`0xA3`** | **`0xE3`** | **`CMUSE_PrmStmPCMTP`** | **PCM-EX Partial 1–4 (+ Unison, Structure, CrossMod, VA, SuperSAW, VCF)** |
| **`0xA4`** | **`0xE4`** | **`CMUSE_PrmStmPCMTP_PENV`** | **PCM-EX Partial Pitch Envelope** |
| **`0xA5`** | **`0xE5`** | **`CMUSE_PrmStmPCMTP_FENV`** | **PCM-EX Partial TVF/VCF Envelope** |
| **`0xA6`** | **`0xE6`** | **`CMUSE_PrmStmPCMTP_AENV`** | **PCM-EX Partial TVA Envelope** |
| **`0xA7`** | **`0xE7`** | **`CMUSE_PrmStmPCMTP_LFO`** | **PCM-EX Partial LFO 1–2 (incl. 16-step LFO)** |
| **`0xA8`** | **`0xE8`** | **`CMUSE_PrmStmPCMTP_EQ`** | **PCM-EX Partial 3-Band EQ** |
| `0xA9` | `0xE9` | `CMUSE_PrmStmPCMRC` | Drum Kit Common |
| `0xAA` | `0xEA` | `CMUSE_PrmStmPCMRQ` | Drum Kit Compressor |
| `0xAB` | `0xEB` | `CMUSE_PrmStmPCMRP` | Drum Kit Key / Partial (88 keys) |
| `0xAC` | `0xEC` | `CMUSE_PrmStmPCMRP_EQ` | Drum Kit Key EQ |
| `0xAD` | `0xED` | `CMUSE_PrmStmVCLB` | System Vocal Take Bus |
| `0xAE` | `0xEE` | `CMUSE_PrmStmVCLP` | System Vocal Processor (`Vocal Total/Dyna/Vefx`) |
| `0xAF` | `0xEF` | `CMUSE_PrmStmVCLU` | System Vocal User Scale |
| `0xB1`–`0xB4` | `0xF1`–`0xF4` | `CMUSE_PrmStmPCMINST*` | Drum Instrument + Pitch/TVF/TVA Envelopes |
| `0xB5`–`0xB7` | `0xF5`–`0xF7` | `CMUSE_PrmStmPCMSC/X/P` | Legacy PCMX Tone (Common / PMT / Partial) |
| `0xB8`–`0xB9` | `0xF8`–`0xF9` | `CMUSE_PrmStmMSMP_*` | User Multisample Common & Split Table |
| `0xBC` | `0xFC` | `CMUSE_PrmStmLPR` | System Looper |
| `0xBD`–`0xBE` | `0xFD`–`0xFE` | `CMUSE_PrmStmGLT1/2` | Global Tone Slots 1 & 2 |
| `0xBF` | `0xE1` | `CMUSE_PrmStmSLIM` | System Limiter |

---

## 3. Exact `UMDW SysCmd` Opcode Table & `Test Mode`

Recovered from `sdram1 0x6181cf0e`–`0x6181cfd8` and `CUMDWRxSysCmd` (`idm1 0x0110be9f`):

| Opcode | Direction | Message / Action |
|---:|---|---|
| `0x0E` | CORE1 → CORE0 | `CORE1 Error ID=%3d Info=%3d` |
| `0x10` | CORE0 → CORE1 | `CORE1 DSP Level Mon Sw: %d` (enables live DSP meter telemetry) |
| `0x11` | CORE0 → CORE1 | `CORE1 Requested to start Mute Off Sequence` |
| `0x12` | CORE0 → CORE1 | `CORE1 Requested to start Mute On Sequence` |
| `0x40` | CORE1 → CORE0 | `CORE1 DSP Ready` |
| `0x42` | CORE1 → CORE0 | `CORE1 Mute On Sequence Done` |
| `0x43` | CORE1 → CORE0 | `CORE1 Mute Off Sequence Done` |
| **`0x60`** | **CORE0 → CORE1** | **`Test Mode Request`** (triggers engineering diagnostic / `CEZUtilConsole` test mode) |
| **`0x61`** | **CORE1 → CORE0** | **`Test Mode Reply '%c'`** |
| **`0xFE`** | **CORE0 → CORE1** | **`Restart Sound Engine`** |

---

## 4. Complete Roland BMC (`ESC11`) DSP Hardware MMIO Register Map

Recovered verbatim from the hardware descriptor table at `sdram1 0x6189ec40`–`0x6189f460`:

| Base Address | Size | Hardware Block | Description |
|---:|---:|---|---|
| `0x41100000` | `0x80` | `Sys Control` | BMC global DSP system control |
| `0x41110000`–`0x4112a000` | `0x1000` × 3 each | `DPCM`, `DPC0`–`DPC5` | Per-DSP parameter coefficient RAM (3 aliased views: IEEE float, SD31 fixed-point, RAW) |
| `0x41130000`–`0x4113a000` | `0x1000` × 3 each | `DP01`, `DP23`, `DP45` | Dual-port inter-DSP shared parameter banks |
| `0x4113c000`–`0x4113c3ff` | `0x400` | `IOMD0/1/2` | Audio bus routing matrices for `DSP4/5`, `DSP2/3`, `DSP0/1` |
| `0x4115a000` | `0x200` | `RMAP` | Renderer channel routing map |
| `0x411d0000`–`0x411da03f` | — | `MXM0/1`, `MXZ0/1`, `MXS0/1`, `MXE0/1` | Renderer → DSP0/DSP1 input mixers |
| `0x41200000`–`0x413fffff` | 2 MB | **`MDSP`** | Master DSP: `DTM0/1` data RAM, `PRGM` (64 KB program RAM), `PRGMPT`, `MTCB` (256 KB), `WM2418` (512 KB work RAM) |
| `0x41400000`–`0x414a7fff` | — | **`DSP0`** | `DT00/01` data RAM, `MX2` (->DSP2), `IPG0` (12 KB), `PRG0` (64 KB microcode RAM), `ENV0` (32 KB) |
| `0x41500000`–`0x415a7fff` | — | **`DSP1`** | `DT10/11` data RAM, `MX3` (->DSP3), `IPG1`, `PRG1` (64 KB), `ENV1` (32 KB) |
| `0x41600000`–`0x416a3fff` | — | **`DSP2`** | `DT20/21` data RAM, `MX4` (->DSP4), `IPG2`, `PRG2` (64 KB), `ENV2` (16 KB) |
| `0x41700000`–`0x417a3fff` | — | **`DSP3`** | `DT30/31` data RAM, `MX5` (->DSP5), `IPG3`, `PRG3` (64 KB), `ENV3` (16 KB) |
| `0x41800000`–`0x418a3fff` | — | **`DSP4`** | `DT40/41` data RAM, `IPG4`, `PRG4` (64 KB), `ENV4` (16 KB) |
| `0x41900000`–`0x419a3fff` | — | **`DSP5`** | `DT50/51` data RAM, `IPG5`, `PRG5` (64 KB), `ENV5` (16 KB) |

---

## 5. CORE1 Patching & Code-Cave Memory Layout (`tools/mv1_core1_patcher.py`)

`DD003_C1A_up.bin` (`0x3fff60` bytes) leaves **301,932 bytes (`0x49b6c`)** of zero-filled free tail space directly after `sdram1.bin` (`0x61800000`..`0x61b783a0`) and **556 KB (`0x87c60`)** below the SDRAM runtime heap (`0x61c00000`).

Example workflow for injecting a Thumb-2 hook into CORE1 safely:
```bash
# 1. Inspect available code-cave address
python3 tools/mv1_core1_patcher.py info ./work/qspi/DD003_C1A

# 2. Compute exact ARMv7-M Thumb-2 BL trampoline bytes
python3 tools/mv1_core1_patcher.py branch 0x61885d18 0x61b78400

# 3. Validate a JSON patch spec with --dry-run (verifies original bytes first)
python3 tools/mv1_core1_patcher.py apply ./work/qspi/DD003_C1A patch.json --dry-run
```
