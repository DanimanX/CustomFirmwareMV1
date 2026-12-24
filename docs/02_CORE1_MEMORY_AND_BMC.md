# 02 — CORE1 Architecture, Memory Map & Roland BMC Hardware

CORE1 (`DD003_C1A_up.bin`) is completely **unencrypted** and runs the entire **ZEN-Core / BMC (Behavior Modeling Core)** sound engine on an **ARM Cortex-M processor with hardware FPU** (Cortex-M4F / Cortex-M7F class).

---

## 1. Toolchain & Binary Artifacts

Inside `DD003_C1A_up.bin` (QSPI container):
1. **`idm1.bin`** (`246,152` bytes / `0x3c188`): Loaded into fast Internal Instruction/Data Memory (IDM/ITCM) at **`0x01100000`**.
2. **`sdram1.bin`** (`3,638,176` bytes / `0x3783a0`): Loaded into external SDRAM at **`0x61800000`**.

Compiler fingerprints:
- **ARM Compiler 5 (`armcc` / `armlink`)** with Thumb-2 instruction set, standard `__scatterload` Region Table (`0x61b77ff4`..`0x61b78094`), and intact **Itanium/ARM EABI C++ RTTI** (**577 classes** recovered).
- Anonymous-namespace mangling confirms C++ source filenames such as `ez_udsp_vocal.cpp`, `ez_udsp_vocal_dyna.cpp`, `ez_udsp_vocal_vefx.cpp`.
- Concurrency primitives (`DSPMgrWaiSemDspProg`, `DSPMgrWaiSemDramioProg`, `ThreadMain`, `S-Timer Monitor`, `Thread Monitor`) point to an embedded RTOS (μITRON / RTX style semaphore + thread scheduler driven by `SysTick` / `SVCall` / `PendSV`).

---

## 2. Exact CORE1 Memory Map

Reconstructed from the Cortex-M vector table in `idm1.bin` and the `armlink` scatter-load table in `sdram1.bin`:

| Region | Start VA | End VA | Size | Description |
|---|---:|---:|---:|---|
| **IDM / ITCM** | `0x01100000` | `0x0113c188` | 246 KB | `idm1.bin`: Vector table, `Reset_Handler`, time-critical BMC/DSP/MIDI/UMDW/Renderer routines |
| **Internal SRAM** | `0x20000000` | `0x200a8ad4` | ~675 KB | `.data` (`0x20080000`–`0x200853b8`), `.bss` (`0x200853b8`–`0x200a8ad4`), Initial MSP (`0x200a81d8`) |
| **SoC Peripherals** | `0x40000000` | `0x40ffffff` | — | PDMAC (`0x40031000`), IPC `CORE Box` (`0x4003c000`), IPC Shared SRAM (`0x40048000`, `0x250` B), UART/IPC (`0x40056000`, `0x40026458`) |
| **CORE0 SDRAM** | `0x60000000` | `0x617fffff` | 24 MB | CORE0 application space (`App1_Main`) |
| **CORE1 SDRAM (Code/RO)** | `0x61800000` | `0x61b783a0` | 3.47 MB | `sdram1.bin`: C++ runtime, ZEN-Core engine, MFX/Reverb/Chorus DSP modules, RTTI, parameter tables, `CEZUtilConsole` |
| **CORE1 SDRAM (Heap/RW)** | `0x61c00000` | `0x61ffffff` | 4.00 MB | Runtime heap/audio buffers (`0x61fffffc` end marker initialized by scatter-loader) |
| **BMC / DSP / Wave Space** | `0x68000000`+ | `0x80ffffff` | — | BMC DSP register bank, Renderer control, ERAM & Wave ROM memory-mapped windows |
| **Cortex-M SCS / Debug** | `0xe0000000` | `0xe0043fff` | — | ITM (`0xe0000e00`/`0xe0000e80`), NVIC, SysTick, `CPACR` FPU enable (`0xe000ed88`), Trace/Custom (`0xe0043000`) |

### Boot Sequence (`Reset_Handler` @ `0x01100dd5`)
1. Enables Cortex-M FPU via `CPACR` (`0xe000ed88`).
2. Initializes ITM debug trace registers (`0xe0000e00`, `0xe0000e80`).
3. Branches to `0x61800001` (`__main` in `sdram1.bin`), which runs `__scatterload` (copying/decompressing `.data` into `0x20080000` and zero-initializing `.bss` at `0x200853b8` and IPC RAM at `0x40048000`).
4. Calls `CORE1_BMCSetup()`, `BMCHardwareCheck()`, `BMCInitWaveBus()`, `BMCInitERAM()`, `BMCInitDAC()`, `BMCInitUDL()`, verifies `Check CORE0 Exists`, enables DSPs (`CORE1_DSPEnable`), and posts `CORE1 DSP Ready` to CORE0.

---

## 3. Cortex-M Vector Table & Hardware Interrupt Map

38 active entries in `idm1.bin` (`0x01100000`):

| Vector | IRQ # | Handler VA | Identified Role |
|---:|---:|---:|---|
| 0 | — | `0x200a81d8` | Initial Main Stack Pointer (MSP) |
| 1 | — | `0x01100dd5` | `Reset_Handler` |
| 2–6 | — | `0x01100e45`–`0x01100e4d` | NMI, HardFault, MemManage, BusFault, UsageFault |
| 11, 12, 14 | — | `0x01100e4f`–`0x01100e53` | SVCall, DebugMon, PendSV |
| 15 | — | `0x011019ad` | `SysTick_Handler` |
| 22 | IRQ6 | `0x011019c5` | RTOS / System Timer / Audio Tick dispatcher |
| 34 | IRQ18 | `0x0112c759` | **PDMAC / DSP DMA** (`0x40031000`, `DSP_listed_memcpy`) |
| 37 | IRQ21 | `0x01100fd7` | **IPC / Serial RX/TX** |
| 38 | IRQ22 | `0x01100ed5` | **IPC / Mailbox** (`0x40056000`, `0x40026458`/`0x40026a78`) |
| 53–68 | IRQ37–52 | `0x0112f029`–`0x0112f155` | **16 identical-stride (`+0x14`) BMC / DMA Channel IRQs** |
| 73–79 | IRQ57–63 | `0x0112e979`–`0x0112eb4d` | **7 identical-stride (`+0x4e`) DSP Unit IRQs (`DSP0`–`DSP5` + `MDSP`)** |

---

## 4. Roland BMC (`ESC11`) Audio & DSP Pipeline

Embedded verbatim inside `sdram1.bin`'s built-in `System Debug DSP Probe` utility:

```
+---+    THRU    +---+   +---+   +---+
|   |-- (510) -->|DSP|-->|DSP|-->|DSP|
| R |-- (511) -->| 0 |-->| 2 |-->| 4 |
| e |            +---+   +---+   +---+
| n |            +---+   +---+   +---+
| d |            |DSP|   |DSP|   |DSP|--> L Ch
|   |            | 1 |   | 3 |   | 5 |--> R Ch
+---+            +---+   +---+   +---+
```

### Hardware Blocks Controlled by CORE1
- **Renderer (`Rend`)**: Hardware PCM/VA voice oscillator & interpolation engine (`CASGNPartPCMEX`, `CASGNPartPCMRhythm`, `CVoicePCMRhythmUSam`, `ESC11 TRUNCATE CANDIDATE SEARCHER`) reading from **Wave ROM (`WAVE 000` / `WAVE 001`)** and **User Sample RAM**.
- **6 Paired Effect/Synthesis DSPs (`DSP0/1`, `DSP2/3`, `DSP4/5`) + Master/Mix DSP (`MDSP`)**:
  - Controlled by `CBmcDspMgr` (vtable `0x61aac450`, methods in fast IDM `0x0112f445`–`0x01132dc9`) and drivers `CFSPDrv01`, `CFSPDrv23`, `CFSPDrv45`, `CFSPDrvM`, `CFSPDrvSys`.
  - Interconnected via hardware mixers `IOMD0/1/2`, `MXE/MXS/MXZ/MXM` bus matrices.
  - Backed by external **ERAM** (Effect RAM for delays/reverbs/looper) and **PDMAC** (Peripheral DMA Controller with LLI chains).
- **Audio Engine Modules in CORE1**:
  - **190 `CMfx*` classes (~95 MFX algorithms)** + **128 `CFsp*` DSP implementations**
  - **8 Reverb engines**: `CRevSRV2000`, `CRevSRV2000_NONLINEAR`, `CRevBINHALL`, `CRevBRHL`, `CRevGS`, `CRevVp`, `CRevRAMCLR`
  - **10 Chorus/Delay engines**: `CChoCE1`, `CChoJU106`, `CChoSDD320`, `CCho2TAPDLY`, `CCho3TAPDLY`, `CChoDLYSPAN`, `CChoSTMORDLY`, `CChoSTTMDLY`, `CChoCHO`
  - **Vocal Processor**: `System Vocal Processor`, `System Vocal Take Bus`, `System Vocal User Scale`, `Vocal Total`, `Vocal Dyna`, `Vocal Vefx`
  - **Looper**: `System Looper` (`CEZSNDTonePrmLPR`, `CMUSE_PrmStmLPR`)
  - **Cross-Product Shared Engine**: Firmware explicitly supports `TARGET_DD003` (MV-1), `TARGET_RPG68` (MC-707/101), `RolandKY022` (AX-Edge), `RolandKY019` (`V-EXP`), and `RolandVEXP_760EP`.
