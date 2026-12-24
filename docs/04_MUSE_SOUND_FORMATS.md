# 04 — Roland MUSE Sound Bank Binary Formats (`DD003_C0C` & `DD003_C1C`)

Every sound bank file inside `DD003_C0C` (Presets) and `DD003_C1C` (Wave/Sample Metadata) uses a uniform, self-describing **28-byte (`0x1c`) MUSE table header** followed by `record_count` fixed-size records. Some files (such as `metronome.bin`) concatenate multiple MUSE tables sequentially.

---

## 1. Relational Data Model (`C0C` Presets → `C1C` Wave Tables → Wave ROM)

```mermaid
flowchart LR
    subgraph C0C["DD003_C0C (CORE0 Presets)"]
        TONE["TONE Record\nPCMX (1,432 B) / PCM-EX (1,632 B)\n4 Partials + Envs + 8 LFOs + 4 EQs"]
        KIT["KIT Record (3,328 B)\nCommon + 6 Comps\n88 Key Slots + 88 Key EQs"]
        INST["INST Record (216 B)\n4 WMT Velocity Layers\n+ Pitch/TVF/TVA Envs"]
    end

    subgraph C1C["DD003_C1C (CORE1 Wave Metadata)"]
        SPF["SPF Multisample (272 B)\n16 B Name + uint16[128] Keymap"]
        WPF["WPF Waveform (36 B)\nStart / Loop / End Addr\nRoot Key + Pitch Step"]
    end

    HW["Hardware Wave ROM\n(WAVE 000 / WAVE 001)"]

    KIT -->|"inst_bank + inst_id"| INST
    INST -->|"wave_bank + wave_num L/R"| SPF
    TONE -->|"Partial 1..4 wave_bank + wave_num L/R"| SPF
    SPF -->|"keymap[midi_note]"| WPF
    WPF -->|"wrom_chip (bit 31) + start/loop/end"| HW
```

---

## 2. Common MUSE Table Header (28 Bytes = `0x1c`)

```c
struct muse_table_header {
    uint16_t type;           // 0x00: 1=WPF, 2=SPF, 3=INST, 4=TONE, 5=KIT
    uint16_t subtype;        // 0x02: 0x11=WPF, 0x20=SPF, 0x12=INST/KIT, 0x14=PCMX, 0x17=PCM-EX
    uint32_t outer_hdr_size; // 0x04: 0x00000010 (16 bytes)
    uint32_t payload_size;   // 0x08: sub_hdr_size + record_count * record_size
    uint32_t prm_ver;        // 0x0c: 29 (0x1d) for PCMX, 39 (0x27) for PCM-EX, 0 for SPF/WPF
    uint16_t record_count;   // 0x10: Number of records in this table
    uint16_t bank_id;        // 0x12: Bank index (e.g. INST: 0=cmn, 2=rpg68, 3=dd003)
    uint32_t sub_hdr_size;   // 0x14: 0x0000000c (12 bytes)
    uint32_t record_size;    // 0x18: Exact byte size per record
};
// Records begin at offset 0x1c (outer_hdr_size + sub_hdr_size).
// Trailing bytes after (0x10 + payload_size) are 0x00 padding to 16-byte alignment.
```

---

## 3. Inventory of MV-1 v1.82 Sound Banks

| Partition | Type | Files | Total Records | Record Size |
|---|---|---|---:|---:|
| `DD003_C0C` | `TONE` (`PCM-EX`) | `tn_pcmEx_dd003_0..4`, `tone_pcmEx_{i5080,ky022,rpg68,slgnd,snsyn}` | **3,044** | `1,632 B` (`0x660`) |
| `DD003_C0C` | `TONE` (`PCMX`) | `tone_pcmx_cmn.bin` | **837** | `1,432 B` (`0x598`) |
| `DD003_C0C` | `KIT` | `kit_pcmx_{cmn,dd003,rpg68}.bin` | **147** | `3,328 B` (`0xd00`) |
| `DD003_C0C` | `INST` | `inst_pcmx_{cmn,dd003,rpg68}.bin` | **833** | `216 B` (`0xd8`) |
| `DD003_C1C` | `SPF` (Multisample) | `spf_muse_{cmn,ax_jd,rpg68,snsyn,metro}.bin` | **2,803** | `272 B` (`0x110`) |
| `DD003_C1C` | `WPF` (Waveform) | `wpf_muse_{cmn,ax_jd,rpg68,snsyn,metro}.bin` | **14,447** | `36 B` (`0x24`) |
| `DD003_C1C` | Test / Metronome | `tone_pcmx_test.bin` (3), `metronome.bin` (14 INST + 1 KIT), `kit/inst_pcmx_metro` | **47** | — |

---

## 4. Exact Record Structures

### A. `WPF` — Wave Parameter Record (`36` bytes = `0x24`)
Maps a single audio waveform stored in the internal Wave ROM (`WAVE 000` / `WAVE 001`):

| Offset | Size | Type | Field |
|---:|---:|---|---|
| `0x00` | 2 | `uint16` | Gain / amplitude scale (`0x0800` / `0x0900`) |
| `0x02` | 2 | `uint16` | Secondary scale (`0x0800`) |
| `0x04` | 4 | `uint32` | `start_addr` in Wave ROM (bit 31 selects Wave ROM chip `0` vs `1`) |
| `0x08` | 4 | `uint32` | `loop_start_addr` (equals `end_addr` for one-shot samples) |
| `0x0c` | 4 | `uint32` | `end_addr` in Wave ROM |
| `0x10` | 1 | `uint8` | `loop_mode` (`0x00` = one-shot, `0x01` = looped) |
| `0x11` | 1 | `uint8` | `root_key` (MIDI note number, e.g. `0x3c` = 60 = C4) |
| `0x12` | 2 | `uint16` | Fine tune / loop flags (`0x8000` for one-shots) |
| `0x14` | 4 | `uint32` | Pitch / sample rate step (`0x10000000` = 1.0 fixed-point) |
| `0x18` | 2 | `int16` | Signed fine-tune / level trim per sample |
| `0x1a` | 6 | — | Codec / loop auxiliary fields |
| `0x20` | 4 | `uint32` | Wave ROM encoding / bank flags (`0x00210278`) |

### B. `SPF` — Sample / Multisample Record (`272` bytes = `0x110`)
Maps all 128 MIDI notes to `WPF` waveform indices:

| Offset | Size | Type | Field |
|---:|---:|---|---|
| `0x00` | 16 | `char[16]` | Null-padded ASCII multisample name (e.g. `"Piano 1 L"`, `"Super Saw"`) |
| `0x10` | 256 | `uint16[128]` | Keymap lookup table: `keymap[midi_note]` = `WPF` index (`0..N-1`) |

### C. `INST` — Drum Instrument Record (`216` bytes = `0xd8`)
Defines a single drum sound with up to 4 WMT (Wave Mix Table) velocity layers:

| Offset | Size | Type | Field |
|---:|---:|---|---|
| `0x00` | 16 | `char[16]` | Space-padded ASCII instrument name |
| `0x11` | 1 | `uint8` | Instrument level (`0..127`) |
| `0x12` | 1 | `uint8` | Original MIDI key (`0x3c` = 60) |
| `0x1e + i*0x20` | `4 × 32` | struct | 4 WMT velocity layers (`uint16 wave_bank`, `uint16 wave_num_l`, `uint16 wave_num_r`, velocity range, gain, pan, tune) |
| `0x9e..0xd7` | 58 | struct | Pitch / TVF / TVA envelopes |

### D. `KIT` — Drum Kit Record (`3,328` bytes = `0xd00`)
Exact breakdown: `160 + 88 × 20 + 88 × 16 = 3,328` bytes (`0x0d00`):

| Offset | Size | Layout | Description |
|---:|---:|---|---|
| `0x0000` | `160` (`0xa0`) | Common + 6 Comps | Kit name (`0x00..0x0f`), Kit Level (`0x14`), 6 Rhythm Compressors (`0x70..0x9f`) |
| `0x00a0` | `1,760` (`0x6e0`) | `88 × 20 B` | **88 Drum Key Slots** (slot `k` = MIDI note `21 + k`; e.g. slot 15 = MIDI 36 Kick). Each 20-byte entry holds `uint16 inst_id` (`+0`), `uint16 inst_bank` (`+4`), `level` (`+6`), `pan` (`+8`), `mute_group` (`+11`), sends & output assign. |
| `0x0780` | `1,408` (`0x580`) | `88 × 16 B` | **88 Per-Key 3-Band EQ Slots** (`+6`: `uint16 low_freq_hz=200`, `mid_freq_hz=1000`, `high_freq_hz=2000`, `mid_q_x10=10`). |

### E. `PCMX Tone` (`1,432` bytes = `0x598`) & `PCM-EX / ZEN-Core Tone` (`1,632` bytes = `0x660`)
Stored in **Struct-of-Arrays** layout! Exact byte-for-byte breakdown:

| Offset | Size | Layout | Sub-Struct (`sdram1.bin` name) |
|---:|---:|---|---|
| `0x000` | `152` (`0x98`) | 1 × 152 B | **`PCMT Common`**: Tone name (`0x00..0x0f`), category (`0x10`), level (`0x14`), pan, bend, MFX, Matrix Ctrl |
| `0x098` | `48` (`0x30`) | `4 × 12 B` | **`PCMT PMT`**: Partial switch (`+0`), key range (`+4..+5`), velocity range (`+8..+9`), fade widths |
| `0x0c8` | `496` (`0x1f0`) | `4 × 124 B` (`0x7c`) | **`PCMT Ptl[0..3]`**: Partial level (`+0x00`), `wave_bank` (`+0x18`), `wave_num_l` (`+0x1a`), `wave_num_r` (`+0x1c`), filter/amp/pitch params |
| `0x2b8` | `96` (`0x60`) | `4 × 24 B` (`0x18`) | **`PCMT Ptl Pitch Env[0..3]`** |
| `0x318` | `96` (`0x60`) | `4 × 24 B` (`0x18`) | **`PCMT Ptl TVF Env[0..3]`** |
| `0x378` | `64` (`0x40`) | `4 × 16 B` (`0x10`) | **`PCMT Ptl TVA Env[0..3]`** |
| `0x3b8` | `416` (`0x1a0`) | `8 × 52 B` (`0x34`) | **`PCMT Ptl LFO[0..3][LFO1..2]`** (includes 16-step Step LFO tables) |
| `0x558` | `64` (`0x40`) | `4 × 16 B` (`0x10`) | **`PCMT Ptl EQ[0..3]`** (`low/mid/high` gains, `200/1000/2000 Hz`, `Q`) |
| `0x598` | `200` (`0xc8`) | **PCM-EX only** | **ZEN-Core Extension Block**: VA OSC type, SuperSAW detune, PWM, CrossMod, VCF models, Fat, Filter Slope |

Sum check: `152 + 48 + 496 + 96 + 96 + 64 + 416 + 64 = 1,432 (0x598)` for `PCMX`; `+ 200 (0xc8) = 1,632 (0x660)` for `PCM-EX`.
