# Roland Verselab MV-1 (`DD003`) — Custom Firmware Research & Tooling

Reverse engineering research, technical architecture documentation, and clean-room open-source Python tooling for studying and developing **Custom Firmware** on the **Roland Verselab MV-1** (internal project codename **`DD003`**, **Roland BMC / ZEN-Core** platform).

> **Legal & Hardware Safety Notice**: This repository contains **exclusively original technical documentation and clean-room analysis/packing tools**. It does **not** redistribute any proprietary Roland binary, ROM, waveform data, or firmware image. To use these tools, you must provide your own official update archive (`mv1_sys_*.zip`). Flashing modified firmware onto real hardware carries a permanent brick risk unless you have an external hardware backup of the QSPI NOR flash.

---

## High-Level Hardware & Firmware Architecture

```mermaid
flowchart TB
    subgraph UPDATE["Update Package (MV1_UPA_up.bin — GNU TAR)"]
        C0A["DD003_C0A_up.bin\nCORE0 App1_Main (Encrypted 64-bit ECB)"]
        C0C["DD003_C0C_up.bin\nCORE0 Presets (QSPI Plaintext — 8 MB)"]
        C1A["DD003_C1A_up.bin\nCORE1 ZEN-Core Engine (QSPI Plaintext — 4 MB)"]
        C1C["DD003_C1C_up.bin\nCORE1 Wave/Sample Tables (QSPI Plaintext — 4 MB)"]
    end

    subgraph SOC["Roland BMC Custom SoC (RolandVDN_BMC / ESC11)"]
        CORE0["CORE0 (App1_Main @ 0x60000000)\nUI / Pads / Sequencer / SD / USB / MIDI"]
        IPC["CORE Box IPC (0x4003c000)\nShared SRAM (0x40048000)\nUMDW / RXDT / MIDI / SysCmd"]
        CORE1["CORE1 (ARM Cortex-M + FPU)\nIDM: 0x01100000 | SDRAM: 0x61800000\n577 C++ RTTI Classes | 3,220 ZEN-Core Params"]
        REND["Hardware Renderer\n128-Voice PCM-EX / VA Engine"]
        DSP["6-DSP Chain (DSP0-DSP5) + MDSP\n95 MFX | 8 Reverbs | 10 Chorus\nVocal Processor | Looper"]
        WROM["Wave ROM (WAVE 000 / 001)\n+ User Sample RAM + ERAM"]

        CORE0 <-->|"Down / Up Mailboxes"| IPC
        IPC <-->|"CPIPCDrv / IRQ21-22"| CORE1
        CORE1 --> REND
        CORE1 -->|"CBmcDspMgr / IRQ57-63"| DSP
        WROM --> REND
        REND --> DSP
        DSP --> OUT["Stereo L/R DAC & Audio Out"]
    end

    C0A -.-> CORE0
    C0C -.-> CORE0
    C1A -.-> CORE1
    C1C -.-> CORE1
```

---

## Key Findings

- **Update Container (`MV1_UPA_up.bin`)**: Uncompressed **GNU TAR** archive containing 4 partition images (`DD003_C0A`, `DD003_C0C`, `DD003_C1A`, `DD003_C1C`), each verified by a standard **IEEE CRC-32** and a 48-byte ASCII trailer (no outer asymmetric signature).
- **Internal `QSPI` Filesystem**: Used by `C0C`, `C1A`, and `C1C` with 4 KB alignment and a 16-bit little-endian word-sum checksum (`sum(uint16_le) mod 0x10000`, verified across 36/36 entries).
- **Asymmetric Dual-Core SoC (`RolandVDN_BMC` / `ESC11`)**:
  - **CORE0 (`DD003_C0A`, `App1_Main` @ `0x60000000`)**: Handles UI, sequencer, pads, display, SD card, and USB. Its payload in the update package is encrypted with a 64-bit block cipher in ECB mode (decrypted by the CORE0 bootloader stored in flash `0x00000000`–`0x000bffff`).
  - **CORE1 (`DD003_C1A`, `idm1.bin` @ `0x01100000` + `sdram1.bin` @ `0x61800000`)**: **100% plaintext** ARM Cortex-M (with hardware FPU) Thumb-2 firmware compiled with ARM Compiler 5 (`armcc`) and **577 intact C++ RTTI classes**. Runs the entire **ZEN-Core / BMC** sound engine: hardware Renderer, **6 chained DSPs (`DSP0`–`DSP5`) + `MDSP`**, ERAM, PDMAC, 95 MFX algorithms, Vocal Processor, Looper, and the built-in interactive engineering console (`CEZUtilConsole`).
  - **CORE0 ↔ CORE1 IPC (`CORE Box` + `UMDW`)**: CORE0 drives CORE1 exclusively via hardware mailboxes (`0x4003c000` / `0x40048000`) transporting MIDI, real-time parameter edits (`RXDT`), system lifecycle commands (`CUMDWRxSysCmd`), and User Sample descriptors.
- **Plaintext MUSE Sound Banks (`DD003_C0C` + `DD003_C1C`)**: **3,884 tones** (`PCMX` + `PCM-EX`), **149 drum kits**, **875 drum instruments**, **2,803 multisamples (`SPF`)**, and **14,447 waveforms (`WPF`)**.

---

## Technical Documentation

| Document | Contents |
|---|---|
| [ARCHITECTURE_ANALYSIS.md](ARCHITECTURE_ANALYSIS.md) | Executive architectural overview of the MV-1 (`DD003`) platform |
| [docs/01_CONTAINER_AND_QSPI.md](docs/01_CONTAINER_AND_QSPI.md) | Exact `MV1_UPA_up.bin` (TAR) container format, CRC-32 trailer, `QSPI` filesystem & `App1_Main` (`C0A`) header |
| [docs/02_CORE1_MEMORY_AND_BMC.md](docs/02_CORE1_MEMORY_AND_BMC.md) | CORE1 Cortex-M memory map, vector/IRQ table (7 DSPs + 16 PDMAC), BMC 6-DSP pipeline & C++ RTTI inventory |
| [docs/03_IPC_UMDW_AND_CONSOLE.md](docs/03_IPC_UMDW_AND_CONSOLE.md) | `CORE Box` (`0x4003c000`) IPC, `UMDW`/`RXDT`/SysEx protocol, 3,220 ZEN-Core parameters & `CEZUtilConsole` |
| [docs/04_MUSE_SOUND_FORMATS.md](docs/04_MUSE_SOUND_FORMATS.md) | Byte-exact layouts for `PCMX Tone` (`0x598`), `PCM-EX Tone` (`0x660`), `KIT` (`0xd00`), `INST` (`0xd8`), `SPF` (`0x110`), `WPF` (`0x24`) |
| [docs/05_CUSTOM_FIRMWARE_ROADMAP.md](docs/05_CUSTOM_FIRMWARE_ROADMAP.md) | 3-tier custom firmware engineering roadmap (Banks → CORE1 ZEN-Core → CORE0 OS) & brick-prevention checklist |
| [docs/06_SYSEX_RXDT_AND_TESTMODE.md](docs/06_SYSEX_RXDT_AND_TESTMODE.md) | Complete `UMDW PRMEdit` (`0x80`–`0xFF`) & `SysCmd` (`0x0E`–`0xFE`, `Test Mode 0x60`) map + BMC DSP MMIO registers (`0x41100000`–`0x419a4000`) |
| [docs/07_PCMEX_TONE_DEEP_MAP.md](docs/07_PCMEX_TONE_DEEP_MAP.md) | Deep byte-exact map of `PCM-EX` (`0x660`) tones including VA, SuperSAW, CrossMod, Ring, Unison & VCF models |

---

## Included Python Tools (`tools/`)

All tools require **Python 3.8+ only** (standard library, zero external dependencies).

### 1. `tools/mv1_fw_tool.py` — Inspector, Unpacker & Bit-Exact Repacker
```bash
# Verify all outer CRC-32 and internal QSPI entry checksums
python3 tools/mv1_fw_tool.py inspect mv1_sys_v182.zip

# Unpack GNU TAR partitions and plaintext QSPI files with manifest.json
python3 tools/mv1_fw_tool.py unpack mv1_sys_v182.zip ./work_unpacked

# Repack (recomputes QSPI checksums & CRC-32s; bit-for-bit SHA-256 identical when unmodified)
python3 tools/mv1_fw_tool.py repack ./work_unpacked ./MV1_UPA_repacked.bin
```

### 2. `tools/mv1_preset_parser.py` — MUSE Sound Bank Parser, Searcher & Editor
```bash
# Summarize all tones, kits, drum instruments, SPF multisamples, and WPF waveforms
python3 tools/mv1_preset_parser.py summary ./work_unpacked/qspi

# Search tones, kits, or instruments by name
python3 tools/mv1_preset_parser.py search ./work_unpacked/qspi "TR-808"

# Export parsed records from a bank to JSON
python3 tools/mv1_preset_parser.py export ./work_unpacked/qspi/DD003_C0C/tn_pcmEx_dd003_0 --limit 10

# Rename a tone or kit in-place while preserving exact file size
python3 tools/mv1_preset_parser.py rename ./work_unpacked/qspi/DD003_C0C/tn_pcmEx_dd003_0 0 "Custom 808 BD"
```

### 3. `tools/mv1_core1_analyzer.py` — CORE1 ARM Cortex-M Static Analyzer
```bash
# Print vector table, scatter-load memory map, RTTI class count, and parameter table summary
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A overview

# List C++ RTTI classes and vtable addresses (with optional substring filter)
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A rtti --filter IPC

# Export all 3,220+ named ZEN-Core / MFX / Vocal / Looper parameters to JSON
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A params -o zencore_params.json

# Scan a Thumb function for PC-relative literal pool constants and BL call targets
python3 tools/mv1_core1_analyzer.py ./work_unpacked/qspi/DD003_C1A func 0x61885d19 --len 0x200
```

### 4. `tools/mv1_sysex_ctrl.py` — Roland SysEx DT1/RQ1 & Internal `UMDW` Protocol Tool
```bash
# Print complete UMDW PRMEdit block IDs (0x80..0xFF) and SysCmd opcodes (incl. Test Mode 0x60)
python3 tools/mv1_sysex_ctrl.py tables

# Build a verified Roland DT1 SysEx message (with optional .syx export or Linux raw MIDI send)
python3 tools/mv1_sysex_ctrl.py dt1 "18 00 20 00" "03 00" --model mv1
```

### 5. `tools/mv1_core1_patcher.py` — Safe ARMv7-M Thumb-2 Code-Cave & Hook Patcher (`DD003_C1A`)
```bash
# Inspect CORE1 binary bounds and 301 KB free SDRAM code-cave space
python3 tools/mv1_core1_patcher.py info ./work_unpacked/qspi/DD003_C1A

# Encode an ARMv7-M Thumb-2 BL trampoline instruction
python3 tools/mv1_core1_patcher.py branch 0x61885d18 0x61b78400

# Validate a declarative JSON patch spec without modifying files
python3 tools/mv1_core1_patcher.py apply ./work_unpacked/qspi/DD003_C1A my_patch.json --dry-run
```

### 6. `tools/mv1_patch_editor.py` — Lossless `PCM-EX` / `PCMX` Tone JSON Editor & VA Patch Builder
```bash
# Dump any factory PCM-EX tone (VA / SuperSAW / CrossMod / VCF / MFX) to editable JSON
python3 tools/mv1_patch_editor.py dump ./work_unpacked/qspi/DD003_C0C/tone_pcmEx_snsyn 0 -o jp8_str1.json

# Generate a custom 4-partial SuperSAW + JUNO VA synth patch ready to inject
python3 tools/mv1_patch_editor.py make-supersaw ./work_unpacked/qspi/DD003_C0C/tone_pcmEx_snsyn -o custom_va.json

# Compile edited JSON back into a 1,632-byte PCM-EX record inside a bank (100% lossless round-trip)
python3 tools/mv1_patch_editor.py inject ./work_unpacked/qspi/DD003_C0C/tone_pcmEx_snsyn 0 custom_va.json -o ./out_bank
```

### Running the Test Suite
```bash
python3 -m unittest discover -s tests -v
```
