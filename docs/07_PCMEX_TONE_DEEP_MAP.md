# 07 — Deep `PCM-EX` / ZEN-Core Tone Binary Map (`0x000`–`0x65F`)

This document provides the verified byte-exact layout of the **1,632-byte (`0x660`) `PCM-EX` / ZEN-Core Tone record** stored in `DD003_C0C` (`tn_pcmEx_dd003_*`, `tone_pcmEx_snsyn`, `tone_pcmEx_i5080`, `tone_pcmEx_ky022`, `tone_pcmEx_rpg68`, `tone_pcmEx_slgnd`), cross-verified against all **1,109 tones** in `tone_pcmEx_snsyn` and **837 tones** in `tone_pcmx_cmn.bin` with **100% lossless round-trip** in `tools/mv1_patch_editor.py`.

---

## 1. Visual Memory Layout of a `PCM-EX` Tone Record (`1,632` Bytes)

```mermaid
flowchart TB
    subgraph BASE["PCMX Compatible Core (0x000..0x597 = 1,432 Bytes)"]
        CMN["0x000..0x097 (152 B)\nPCMT Common\nName, Cat, Level, Octave, AnalogFeel\nMono/Poly, Portamento, Bend, MFX (0..93) + 32 Params"]
        PMT["0x098..0x0C7 (48 B)\nPCMT PMT (4 x 12 B)\nPartial Switch, Key Range, Vel Range, Fades"]
        PTL["0x0C8..0x2B7 (496 B)\nPCMT Ptl[0..3] (4 x 124 B)\nLevel, Tune, Pan, Wave Group/L/R, FXM\nTVF Mode, Cutoff (0..1023), Resonance (0..1023)"]
        ENV["0x2B8..0x3B7 (256 B)\nEnvelopes (4 Partials)\nPitch Env (4x24 B) | TVF Env (4x24 B) | TVA Env (4x16 B)"]
        LFO["0x3B8..0x557 (416 B)\nDual LFOs (8 x 52 B)\nWaveform, Rate (0..1023), 16-Step LFO Tables"]
        EQ["0x558..0x597 (64 B)\nPartial EQs (4 x 16 B)\nLow/Mid/High Gain & Freq (Hz), Mid Q"]
        CMN --> PMT --> PTL --> ENV --> LFO --> EQ
    end

    subgraph EXT["ZEN-Core / PCM-EX Extension Block (0x598..0x65F = 200 Bytes)"]
        EXT_C["0x598..0x5CF (56 B)\nPCM-EX Common Ext\nUnison (Sw/Size/Detune), Pitch Drift, Condition\nStructure 1-2/3-4 (SYNC/RING/XMOD/XMOD2), Ring & CrossMod"]
        EXT_P["0x5D0..0x65F (144 B = 4 x 36 B)\nPCM-EX Partial Ext[0..3]\nOSC Type (PCM/VA/PCM-Sync/SuperSAW/Noise)\nVA Wave (9 types incl. JUNO), PW/PWM, SuperSAW Detune\nHPF, Filter Type (TVF/VCF), Slope (-12/-18/-24 dB), Fat, VCF 1..4"]
        EXT_C --> EXT_P
    end

    EQ --> EXT_C
```

---

## 2. Verified Key Field Offsets

### A. `PCMT Common` (`0x000`–`0x097`, 152 Bytes)
| Offset | Type | Field | Range / Enum |
|---:|---|---|---|
| `0x000` | `char[16]` | Tone Name | Space-padded ASCII |
| `0x010` | `uint8` | Category ID | Tone category |
| `0x014` | `uint8` | Tone Level | `0..127` |
| `0x01b` | `int8` | Octave Shift | `-3..+3` |
| `0x01d` | `uint8` | Analog Feel | `0..127` |
| `0x01e` | `uint8` | Mono / Poly | `0=MONO`, `1=POLY` |
| `0x01f` | `uint8` | Legato Switch | `0=OFF`, `1=ON` |
| `0x021` | `uint8` | Portamento Switch | `0=OFF`, `1=ON` |
| `0x022` | `uint8` | Portamento Mode | `0=NORMAL`, `1=LEGATO` |
| `0x026` | `uint16` | Portamento Time | `0..1023` |
| `0x028` | `uint8` | Bend Range Up | `0..48` semitones |
| `0x029` | `uint8` | Bend Range Down | `0..48` semitones |
| `0x040` | `uint8` | **MFX Type** | **`0..93`** (94 built-in MFX algorithms) |
| `0x041` | `uint8` | MFX Switch | `0=OFF`, `1=ON` |
| `0x042` | `uint8` | MFX Chorus Send | `0..127` |
| `0x043` | `uint8` | MFX Reverb Send | `0..127` |
| `0x050` | `int16[32]` | MFX Parameters 1–32 | Algorithm-dependent values |

### B. `PCMT Ptl[p]` (`0x0C8 + p * 0x7C`, 124 Bytes × 4)
| Rel. Offset | Type | Field | Range / Enum |
|---:|---|---|---|
| `+0x00` | `uint8` | Partial Level | `0..127` |
| `+0x02` | `int8` | Coarse Tune | `-48..+48` semitones |
| `+0x03` | `int8` | Fine Tune | `-50..+50` cents |
| `+0x06` | `int8` | Pan | `-64 (L64) .. +63 (63R)` |
| `+0x10` | `uint8` | Chorus Send | `0..127` |
| `+0x11` | `uint8` | Reverb Send | `0..127` |
| `+0x18` | `uint16` | Wave Group ID | `0..16383` |
| `+0x1a` | `uint16` | Wave Number L | `0..16383` |
| `+0x1c` | `uint16` | Wave Number R | `0..16383` |
| `+0x1e` | `uint8` | Wave Gain | `0=-18, 1=-12, 2=-6, 3=0, 4=+6, 5=+12 dB` |
| `+0x1f` | `uint8` | FXM Switch | `0=OFF`, `1=ON` |
| `+0x20` | `uint8` | FXM Color | `1..4` |
| `+0x21` | `uint8` | FXM Depth | `0..16` |
| `+0x22` | `int16` | Pitch Keyfollow | `-200..+200` |
| **`+0x25`** | **`uint8`** | **TVF Filter Mode** | **`0=OFF, 1=LPF, 2=BPF, 3=HPF, 4=PKG, 5=LPF2, 6=LPF3`** |
| **`+0x28`** | **`uint16`** | **TVF Cutoff Frequency** | **`0..1023`** |
| `+0x2a` | `int16` | TVF Cutoff Keyfollow | `-200..+200` |
| **`+0x2e`** | **`uint16`** | **TVF Resonance** | **`0..1023`** |

### C. `PCM-EX` Common Extension (`0x598`–`0x5CF`, 56 Bytes)
| Abs. Offset | Type | Parameter ID | Field | Range / Enum |
|---:|---|---:|---|---|
| `0x598` | `uint8` | `0x04e8` | **Unison Switch** | `0=OFF`, `1=ON` |
| `0x599` | `uint8` | `0x04e9` | **Unison Size** | `2..8` voices |
| `0x59a` | `uint8` | `0x04ea` | **Unison Detune** | `0..100` |
| `0x5ac` | `uint8` | `0x04f0` | **Structure 1–2** | **`0=OFF, 1=SYNC, 2=RING, 3=XMOD, 4=XMOD2`** |
| `0x5ad` | `uint8` | `0x04f1` | **Structure 3–4** | **`0=OFF, 1=SYNC, 2=RING, 3=XMOD, 4=XMOD2`** |
| `0x5b0` | `uint8` | `0x04f2` | RING 1–2 Level | `0..127` |
| `0x5b1` | `uint8` | `0x04f3` | RING 3–4 Level | `0..127` |
| `0x5b2`–`0x5b5` | `uint8[4]` | `0x04f4`–`0x04f7` | RING OSC 1–4 Levels | `0..127` |
| `0x5b8` | `uint16` | `0x04f8` | CrossMod 1–2 Depth | `0..10800` cents |
| `0x5ba` | `uint16` | `0x04f9` | CrossMod 3–4 Depth | `0..10800` cents |
| `0x5bc`–`0x5bf` | `uint8[4]` | `0x04fa`–`0x04fd` | CrossMod OSC 1–4 Levels | `0..127` |

### D. `PCM-EX` Partial Extension (`0x5D0 + p * 0x24`, 36 Bytes × 4)
Matches master parameter IDs `0x0501`–`0x0516` in exact sequential order:

| Rel. Offset | Type | Parameter ID | Field | Range / Enum |
|---:|---|---:|---|---|
| **`+0x00`** | **`uint8`** | `0x0501` | **OSC Type** | **`0=PCM, 1=VA, 2=PCM-Sync, 3=SuperSAW, 4=Noise`** |
| **`+0x01`** | **`uint8`** | `0x0502` | **VA Waveform** | **`0=SAW, 1=SQR, 2=TRI, 3=SIN, 4=RAMP, 5=JUNO, 6=TRI2, 7=TRI3, 8=SIN2`** |
| `+0x02` | `uint16` | `0x0503` | PCM-Sync Wave Number | `0..16383` |
| `+0x04` | `uint8` | `0x0504` | Pulse Width | `0..127` (`64` = 50%) |
| `+0x05` | `int8` | `0x0505` | PWM Depth | `-63..+63` |
| **`+0x06`** | **`uint8`** | `0x0506` | **SuperSAW Detune** | **`0..127`** |
| `+0x07` | `uint8` | `0x0507` | Click Type | `0=SOFT, 1=HARD, 2=NATURAL, 3=OFF` |
| `+0x08` | `uint16` | `0x0508` | HPF Cutoff | `0..1023` |
| **`+0x0a`** | **`uint8`** | `0x0509` | **Filter Type** | **`0=TVF, 1=VCF`** |
| **`+0x0b`** | **`uint8`** | `0x050a` | **Filter Slope** | **`0=-12 dB, 1=-18 dB, 2=-24 dB/Oct`** |
| `+0x0c` | `uint8` | `0x050b` | ADSR Env Switch | `0=OFF`, `1=ON` |
| **`+0x0d`** | **`uint8`** | `0x050c` | **Fat** | **`0..127`** |
| **`+0x0e`** | **`uint8`** | `0x050d` | **VCF Type** | **`0..3` (displayed as `1..4`)** |
| `+0x0f` | `uint8` | `0x050e` | OSC Attenuator | `0..255` |
| `+0x10` | `uint8` | `0x050f` | Cutoff Keyfollow Base | `0..127` (`60` = C4) |
| `+0x11` | `uint8` | `0x0510` | VA Waveform Invert Sw | `0=OFF`, `1=ON` |
| `+0x12` | `int8` | `0x0511` | TVF Env Fine Depth | `-63..+63` |
| `+0x13`–`0x15` | `uint8[3]` | `0x0512`–`0x0514` | PENV/FENV/AENV LFO Trigger Sw | `0=OFF`, `1=ON` |
| `+0x16` | `uint8` | `0x0515` | Pitch Down Depth | `0..120` |
| `+0x17` | `uint8` | `0x0516` | VCF Gain Correction | `0..127` |

---

## 3. Empirical Verification on MV-1 v1.82 `tone_pcmEx_snsyn` (1,109 Tones = 4,436 Partials)
- **OSC Types**: `PCM` = 3,480 | `SuperSAW` = 567 | `VA` = 389 (`SQR`: 365, `SAW`: 23, `TRI`: 1)
- **Filter Types**: `VCF` = 3,836 | `TVF` = 600
- **Filter Slopes**: `-24 dB/Oct` = 2,872 | `-12 dB/Oct` = 1,542 | `-18 dB/Oct` = 22
- **Unison Active**: 38 tones (`2/4/6/8` voices) | **Ring Mod Active**: 23 tones
- **Lossless Round-Trip**: `1,109/1,109` `PCM-EX` tones and `837/837` `PCMX` tones verified byte-for-byte identical via `tools/mv1_patch_editor.py`.
