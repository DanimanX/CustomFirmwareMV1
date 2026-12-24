# 03 — Inter-Core IPC (`CORE Box`), `UMDW` Protocol & `CEZUtilConsole`

Because CORE0 never touches the BMC DSPs or Wave ROM directly, **understanding the CORE0 ↔ CORE1 interface is the foundation for controlling the ZEN-Core engine from any custom firmware**.

---

## 1. Inter-Core Boot & Real-Time Control Sequence

```mermaid
sequenceDiagram
    participant C0 as CORE0 (App1_Main)
    participant BOX as CORE Box IPC (0x4003c000 / SRAM 0x40048000)
    participant C1 as CORE1 (CPIPCDrv / UMDW / ZEN-Core)

    Note over C1: Reset_Handler -> BMCSetup -> BMCHardwareCheck -> DSPEnable
    C1->>BOX: Send CoreBox (Up): "CORE1 DSP Ready"
    BOX->>C0: Notify CORE1 Ready

    C0->>BOX: Send CoreBox (Down): Mute Off Sequence Request
    BOX->>C1: IRQ21/22 -> CUMDWRxSysCmd
    C1->>BOX: Send CoreBox (Up): "CORE1 Mute Off Sequence Done"

    loop Real-Time Performance & Editing
        C0->>BOX: UMDW MIDI (Note On/Off, CC, PC, PitchBend)
        BOX->>C1: CMIDIRx / CMIDIToUMDW -> Voice Assign & Renderer
        C0->>BOX: UMDW RXDT / Block Edit (SysEx Param Stream)
        BOX->>C1: CUMDWRxPRMEdit -> Live CMUSE_PrmStm Update
        C1-->>BOX: Optional Telemetry (DSP Level Mon / TXMIDI / Errors)
        BOX-->>C0: Up Mailbox Notification
    end
```

---

## 2. Low-Level Hardware IPC (`CORE Box` & `CPIPCDrv`)

CORE0 and CORE1 communicate via bidirectional hardware mailboxes called **`CORE Box`** (plus a dedicated **`DSP CORE Box`** for DSP diagnostics):

- **Direction 1**: `CORE0 -> CORE1 (Down)` — commands, MIDI, parameter edits, system requests from UI/sequencer to ZEN-Core.
- **Direction 2**: `CORE0 <- CORE1 (Up)` — DSP ready status, mute handshake, error codes, TX MIDI, level meter data, test mode replies.
- **Hardware Registers & Memory**:
  - `0x4003c000`: `CORE Box` hardware control/status/mailbox base (referenced directly by `CEZUtilCoreBox` @ `0x61885e06`).
  - `0x40048000` (`0x250` bytes): Zero-initialized IPC shared SRAM region (configured in `armlink` scatter table).
  - `0x40056000` / `0x40026458` / `0x40026a78`: Mailbox/serial notification registers serviced by `IRQ21` (`0x01100fd7`) and `IRQ22` (`0x01100ed5`).
- **C++ Driver Classes**:
  - `CPIPCDev` (typeinfo `0x61aa9cfc`) — abstract IPC device interface.
  - `CPIPCDrv` (vtable `0x61ab21f8`) — concrete IPC driver (`0x61804b6f`, `0x61804b83`, `0x61804b97`, `0x61804bab`, common worker `0x61805fae`).
  - Each mailbox slot has an `ID`, `Status` (`----` / `BUSY`), `Address`, `<Head>`, and `<Data>` (`Recv CoreBox (ID=%2d)`, `Send CoreBox (ID=%2d)`).

---

## 3. High-Level Protocol (`UMDW` / `RXDT` / MIDI / SysEx)

Messages transported over `CORE Box` are decoded by Roland's **`UMDW`** (Unified MIDI/Data Wrapper) subsystem:

| C++ Class | VTable VA | Methods | Responsibility |
|---|---:|---|---|
| `CMIDIRx` | `0x61ab1f5c` | `0x01120433` | Incoming MIDI byte/packet stream handler (`RXMIDI`) |
| `CMIDIToUMDW` | `0x61aa9bd0` | — | Converts raw MIDI / SysEx messages into internal UMDW packets |
| `CUMDWRx` | `0x61aa7b80` | — | Base UMDW receiver |
| `CUMDWRxPRMEdit` | `0x61aaf918` | `0x0110b5fd`, `0x0110b717` | Real-time parameter edit (`RXDT` / `Block Edit`) into ZEN-Core RAM |
| `CUMDWRxSysCmd` | `0x61aae7f4` | `0x0110be9f`, `0x01133fbd` | System lifecycle & hardware commands |
| `CUMDWTx` | `0x61ab1fd0` | `0x011213d9`, `0x01133fbf` | Outgoing MIDI/status packets (`TXMIDI(UMDW)`) |
| `CEfctMIDIIn` | `0x61aaca60` | `0x0112113d`, `0x618836e1` | MIDI control routing directly to MFX/DSP modules |

### Documented `UMDW` Message Types (from CORE1 Strings & Handlers)
1. **Channel MIDI Events**:
   - `Note Off`, `Note On`, `Poly Aftertouch`, `CC` (`CC#5` Portamento Time, `CC#7` Level, `CC#10` Pan, `CC#65` Portamento Sw, `CC#71` Resonance, `CC#72` Release, `CC#73` Attack, `CC#74` Cutoff, `CC#75` Decay, `CC#76/77/78` Vibrato, `CC#91` Reverb Send, `CC#93` Chorus Send, `RPN#1/#2` Fine/Coarse Tune), `Program Change`, `Channel Aftertouch`, `Pitch Bend`.
2. **SysEx / `RXDT` Parameter Edits**:
   - Packetized as `SysEx Body %02X %02X %02X` and `SysEx End1/End2/End3`.
   - `RXDT` & `Block Edit %02Xh` write directly into active parameter streams (`CMUSE_PrmStm*`).
   - `Mist Ctrl Dev%3d Num%3d Val%5d` (controller/hardware surface events).
3. **System Commands (`CUMDWRxSysCmd`)**:
   - `CORE1 DSP Ready`
   - `CORE1 Requested to start Mute On Sequence` → `CORE1 Mute On Sequence Done`
   - `CORE1 Requested to start Mute Off Sequence` → `CORE1 Mute Off Sequence Done`
   - `CORE1 DSP Level Mon Sw: %d` (enables/disables live DSP level telemetry)
   - `CORE1 Error ID=%3d Info=%3d`
   - `Restart Sound Engine`
   - `Test Mode Request` → `Test Mode Reply '%c'`
   - Sync / Boot flags: `CORE0_SYNC_MODE`, `CORE1_LOAD_QSPI`, `RHY_LOAD_QSPI`, `CORE0_F8_SW`.

---

## 4. Full ZEN-Core Parameter Space Inside CORE1 (3,220 Parameters)

Although the MV-1's stock UI (`CORE0`) exposes only simplified macro controls, CORE1 contains **the complete ZEN-Core synthesizer & effects parameter engine**, verified by two contiguous pointer tables inside `sdram1.bin`:

- **Table 1 (`VA 0x6189f488`, 759 entries)**: System (`SoundMode`, `MasterKeyShift`, `MasterTune`, `Master Level`), Looper, Vocal Processor (`Vocal Total`, `Vocal Dyna`, `Vocal Vefx`, `Vocal User Scale`), Part parameters (`Part Cutoff/Reso/Attack/Decay/Release`, `Scale Tune`, `Output Assign`), and Tone Common/PMT/Partial basics.
- **Table 2 (`VA 0x618a0068`, 2,461 entries)**: Full 4-partial ZEN-Core synthesis & MFX parameters — including **Virtual Analog (`OSC Type`, `VA Waveform`, `VA Waveform Invert Switch`, `Pulse Width`, `PWM Depth`, `SuperSAW Detune`, `Fat`)**, **CrossMod (`CrossMod3-4 Depth`, `CrossMod OSC1-4 Level`, `CrossMod2 1-2/3-4 Depth`, `Partial Phase Lock`)**, **VCF/Filter models (`Filter Type`, `Filter Slope`, `VCF Type`, `HPF Cutoff`, `VCF Gain Correction`)**, **4-stage Pitch/TVF/TVA Envelopes**, **Dual Step LFOs**, and all **95 MFX + Reverb + Chorus + EQ** parameters.

Export the complete list directly from your own firmware image using:
```bash
python3 tools/mv1_core1_analyzer.py <c1a_dir> params -o zencore_params.json
```

---

## 5. Built-in Engineering Console (`CEZUtilConsole`)

CORE1 includes a full interactive text-UI engineering console (`CEZUtilConsole`, vtable `0x61aae99c`, softkeys `F3`–`F8`) with live trace flags in SRAM (`0x2008050d`–`0x2008050f`, `0x200821f9` for `RXDTDmp`, `ASGNDmp`, `DmpNote`, `DmpCtrl`).

### Available Console Modules (Recovered from `CEZUtil*` Classes)
| Module | Class | Capabilities |
|---|---|---|
| `Version` | `CEZUtilVer` | CORE0/CORE1 versions, build #, date, BMC chip count, sample rate (`44.1KHz`), max/total voices |
| `EZ-Console` | `CEZUtilConsole` | Toggle live dumps (`RXDTDmp`, `ASGNDmp`, `DmpNote`, `DmpCtrl`) |
| `CORE Box` / `DSP CORE Box` | `CEZUtilCoreBox`, `CEZUtilDSPCoreBox` | Inspect/Send/Recv live CORE0↔CORE1 IPC mailboxes |
| `Voice Monitor` / `ASGN VDSP` | `CEZUtilVoice`, `CEZUtilAsgnVDsp` | Real-time polyphony, voice stealing (`ESC11 TRUNCATE`), DSP step utilization |
| `DSP Probe` / `DSP Dump` / `DSP Test` | `CEZUtilDSPProbe`, `CEZUtilDSPDump`, `CEZUtilDSPTestMode` | Inspect `DSP0`–`DSP5` + `MDSP` pipelines, ERAM fill/verify tests (`0x5555`/`0xaaaa`), `Renderer Linear PCM THRU` |
| `SND Param` / `DSP Param` | `CEZUtilSNDPrm`, `CEZUtilDSPPrm` | Live read/edit of every ZEN-Core and DSP parameter |
| `User Sample Info` | `CEZUtilUserSamplePrm` | Inspect loaded User Sample addresses & sizes in SDRAM |
| `QSPI DUMP` / `QSPI BLOCK` | `CEZUtilQSPIDump`, `CEZUtilQSPIBlock` | Dump QSPI flash blocks and compute live CRC-32 / QSPI checksums |
| `WAVE DUMP` / `WAVE CSUM` / `Wave Info` | `CEZUtilWaveDump`, `CEZUtilWaveCSum`, `CEZUtilWaveInfo` | Inspect Wave ROM IDs (`WAVE 000`, `WAVE 001`), dump raw bytes, run CRC-32 checks |
| `PDMAC Xfer` / `FIFO` / `MTCB` / `VTCB` | `CEZUtilPDMAC`, `CEZUtilFIFO` | DMA LLI chain diagnostics, queue overflow checks, RTOS thread/task monitor |
