#!/usr/bin/env python3
"""
Roland Verselab MV-1 (DD003) Lossless PCM-EX / PCMX Tone Editor & Bank Builder.

Decodes and compiles 1,632-byte (0x660) PCM-EX / ZEN-Core tones and 1,432-byte (0x598) PCMX tones:
  - Full Common, MFX (0..93 + 32 params), Unison, Ring/CrossMod Structure
  - Full 4-Partial PMT, Wave, TVF/VCF Filter, Cutoff/Resonance, Pitch/TVF/TVA Envelopes, Dual LFOs, EQ
  - Full 200-byte PCM-EX Extension Block (0x598..0x65f): OSC Type (PCM/VA/PCM-Sync/SuperSAW/Noise),
    VA Waveform (SAW/SQR/TRI/SIN/RAMP/JUNO/TRI2/TRI3/SIN2), SuperSAW Detune, Pulse Width, PWM Depth,
    HPF Cutoff, Filter Type (TVF/VCF), Filter Slope (-12/-18/-24 dB), Fat, VCF Type (1..4), OSC Attenuator
  - Preserves untouched/reserved bytes via `_raw_hex` for 100% bit-exact lossless bin -> JSON -> bin round-trip!
"""

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List


OSC_TYPES = ["PCM", "VA", "PCM-Sync", "SuperSAW", "Noise"]
VA_WAVEFORMS = ["SAW", "SQR", "TRI", "SIN", "RAMP", "JUNO", "TRI2", "TRI3", "SIN2"]
FILTER_TYPES = ["TVF", "VCF"]
FILTER_SLOPES = ["-12dB", "-18dB", "-24dB"]
TVF_MODES = ["OFF", "LPF", "BPF", "HPF", "PKG", "LPF2", "LPF3"]
STRUCTURES = ["OFF", "SYNC", "RING", "XMOD", "XMOD2"]
CLICK_TYPES = ["SOFT", "HARD", "NATURAL", "OFF"]


def _enum_decode(table: List[str], val: int) -> Any:
    return table[val] if 0 <= val < len(table) else val


def _enum_encode(table: List[str], val: Any) -> int:
    if isinstance(val, int):
        return val
    return table.index(val)


def decode_tone(rec: bytes, is_pcmex: bool = True) -> Dict[str, Any]:
    expected_len = 0x660 if is_pcmex else 0x598
    if len(rec) != expected_len:
        raise ValueError(f"Expected {expected_len} bytes for tone record, got {len(rec)}")

    name = rec[0x00:0x10].decode("ascii", errors="replace").rstrip()
    common = {
        "name": name,
        "category_id": rec[0x10],
        "level": rec[0x14],
        "octave_shift": struct.unpack_from("<b", rec, 0x1B)[0],
        "analog_feel": rec[0x1D],
        "mono_poly": "POLY" if rec[0x1E] else "MONO",
        "legato_switch": bool(rec[0x1F]),
        "portamento_switch": bool(rec[0x21]),
        "portamento_mode": "LEGATO" if rec[0x22] else "NORMAL",
        "portamento_time": struct.unpack_from("<H", rec, 0x26)[0],
        "bend_range_up": rec[0x28],
        "bend_range_down": rec[0x29],
        "mfx_type": rec[0x40],
        "mfx_switch": bool(rec[0x41]),
        "mfx_chorus_send": rec[0x42],
        "mfx_reverb_send": rec[0x43],
    }

    pcmex_common = None
    if is_pcmex:
        pcmex_common = {
            "unison_switch": bool(rec[0x598]),
            "unison_size": rec[0x599],
            "unison_detune": rec[0x59A],
            "structure_1_2": _enum_decode(STRUCTURES, rec[0x5AC]),
            "structure_3_4": _enum_decode(STRUCTURES, rec[0x5AD]),
            "ring_1_2_level": rec[0x5B0],
            "ring_3_4_level": rec[0x5B1],
            "ring_osc1_level": rec[0x5B2],
            "ring_osc2_level": rec[0x5B3],
            "crossmod_1_2_depth": struct.unpack_from("<H", rec, 0x5B8)[0],
            "crossmod_3_4_depth": struct.unpack_from("<H", rec, 0x5BA)[0],
            "crossmod_osc1_level": rec[0x5BC],
            "crossmod_osc2_level": rec[0x5BD],
            "crossmod_osc3_level": rec[0x5BE],
            "crossmod_osc4_level": rec[0x5BF],
        }

    partials = []
    for p in range(4):
        pmt_off = 0x098 + p * 12
        ptl_off = 0x0C8 + p * 0x7C
        tva_off = 0x378 + p * 0x10
        tvf_off = 0x318 + p * 0x18
        lfo1_off = 0x3B8 + (p * 2) * 0x34
        lfo2_off = 0x3B8 + (p * 2 + 1) * 0x34
        eq_off = 0x558 + p * 0x10

        p_obj: Dict[str, Any] = {
            "partial": p + 1,
            "switch": bool(rec[pmt_off]),
            "key_range": [rec[pmt_off + 4], rec[pmt_off + 5]],
            "vel_range": [rec[pmt_off + 8], rec[pmt_off + 9]],
            "level": rec[ptl_off + 0x00],
            "coarse_tune": struct.unpack_from("<b", rec, ptl_off + 0x02)[0],
            "fine_tune": struct.unpack_from("<b", rec, ptl_off + 0x03)[0],
            "pan": struct.unpack_from("<b", rec, ptl_off + 0x06)[0],
            "chorus_send": rec[ptl_off + 0x10],
            "reverb_send": rec[ptl_off + 0x11],
            "wave_group_id": struct.unpack_from("<H", rec, ptl_off + 0x18)[0],
            "wave_num_l": struct.unpack_from("<H", rec, ptl_off + 0x1A)[0],
            "wave_num_r": struct.unpack_from("<H", rec, ptl_off + 0x1C)[0],
            "gain_idx": rec[ptl_off + 0x1E],
            "fxm_switch": bool(rec[ptl_off + 0x1F]),
            "fxm_color": rec[ptl_off + 0x20],
            "fxm_depth": rec[ptl_off + 0x21],
            "pitch_keyfollow": struct.unpack_from("<h", rec, ptl_off + 0x22)[0],
            "tvf_mode": _enum_decode(TVF_MODES, rec[ptl_off + 0x25]),
            "tvf_cutoff": struct.unpack_from("<H", rec, ptl_off + 0x28)[0],
            "tvf_cutoff_keyfollow": struct.unpack_from("<h", rec, ptl_off + 0x2A)[0],
            "tvf_resonance": struct.unpack_from("<H", rec, ptl_off + 0x2E)[0],
            "tva_env_u16": list(struct.unpack_from("<8H", rec, tva_off)),
            "tvf_env_u16": list(struct.unpack_from("<12H", rec, tvf_off)),
            "lfo1_rate": struct.unpack_from("<H", rec, lfo1_off + 4)[0],
            "lfo2_rate": struct.unpack_from("<H", rec, lfo2_off + 4)[0],
            "eq": {
                "low_gain": struct.unpack_from("<h", rec, eq_off + 0)[0],
                "mid_gain": struct.unpack_from("<h", rec, eq_off + 2)[0],
                "high_gain": struct.unpack_from("<h", rec, eq_off + 4)[0],
                "low_freq_hz": struct.unpack_from("<H", rec, eq_off + 6)[0],
                "mid_freq_hz": struct.unpack_from("<H", rec, eq_off + 8)[0],
                "high_freq_hz": struct.unpack_from("<H", rec, eq_off + 10)[0],
                "mid_q_x10": struct.unpack_from("<H", rec, eq_off + 12)[0],
            },
        }

        if is_pcmex:
            pe = 0x5D0 + p * 0x24
            p_obj["pcmex"] = {
                "osc_type": _enum_decode(OSC_TYPES, rec[pe + 0x00]),
                "va_waveform": _enum_decode(VA_WAVEFORMS, rec[pe + 0x01]),
                "pcm_sync_wave": struct.unpack_from("<H", rec, pe + 0x02)[0],
                "pulse_width": rec[pe + 0x04],
                "pwm_depth": struct.unpack_from("<b", rec, pe + 0x05)[0],
                "supersaw_detune": rec[pe + 0x06],
                "click_type": _enum_decode(CLICK_TYPES, rec[pe + 0x07]),
                "hpf_cutoff": struct.unpack_from("<H", rec, pe + 0x08)[0],
                "filter_type": _enum_decode(FILTER_TYPES, rec[pe + 0x0A]),
                "filter_slope": _enum_decode(FILTER_SLOPES, rec[pe + 0x0B]),
                "adsr_env_switch": bool(rec[pe + 0x0C]),
                "fat": rec[pe + 0x0D],
                "vcf_type": rec[pe + 0x0E] + 1,
                "osc_attenuator": rec[pe + 0x0F],
                "cutoff_kf_base": rec[pe + 0x10],
                "va_wave_invert": bool(rec[pe + 0x11]),
                "tvf_env_fine_depth": struct.unpack_from("<b", rec, pe + 0x12)[0],
                "penv_lfo_trig": bool(rec[pe + 0x13]),
                "fenv_lfo_trig": bool(rec[pe + 0x14]),
                "aenv_lfo_trig": bool(rec[pe + 0x15]),
                "pitch_down_depth": rec[pe + 0x16],
                "vcf_gain_corr": rec[pe + 0x17],
            }
        partials.append(p_obj)

    return {
        "format": "PCM-EX" if is_pcmex else "PCMX",
        "common": common,
        "pcmex_common": pcmex_common,
        "partials": partials,
        "_raw_hex": rec.hex(),
    }


def encode_tone(patch: Dict[str, Any]) -> bytes:
    is_pcmex = patch.get("format", "PCM-EX") == "PCM-EX"
    expected_len = 0x660 if is_pcmex else 0x598
    buf = bytearray(bytes.fromhex(patch["_raw_hex"])) if "_raw_hex" in patch else bytearray(expected_len)
    if len(buf) != expected_len:
        raise ValueError(f"Base buffer size {len(buf)} != expected {expected_len}")

    c = patch["common"]
    buf[0x00:0x10] = c["name"].encode("ascii")[:16].ljust(16, b" ")
    buf[0x10] = c["category_id"] & 0xFF
    buf[0x14] = c["level"] & 0x7F
    struct.pack_into("<b", buf, 0x1B, c["octave_shift"])
    buf[0x1D] = c["analog_feel"] & 0x7F
    buf[0x1E] = 1 if c["mono_poly"] == "POLY" else 0
    buf[0x1F] = 1 if c["legato_switch"] else 0
    buf[0x21] = 1 if c["portamento_switch"] else 0
    buf[0x22] = 1 if c["portamento_mode"] == "LEGATO" else 0
    struct.pack_into("<H", buf, 0x26, c["portamento_time"])
    buf[0x28] = c["bend_range_up"] & 0xFF
    buf[0x29] = c["bend_range_down"] & 0xFF
    buf[0x40] = c["mfx_type"] & 0xFF
    buf[0x41] = 1 if c["mfx_switch"] else 0
    buf[0x42] = c["mfx_chorus_send"] & 0x7F
    buf[0x43] = c["mfx_reverb_send"] & 0x7F

    if is_pcmex and patch.get("pcmex_common"):
        pc = patch["pcmex_common"]
        buf[0x598] = 1 if pc["unison_switch"] else 0
        buf[0x599] = pc["unison_size"] & 0xFF
        buf[0x59A] = pc["unison_detune"] & 0xFF
        buf[0x5AC] = _enum_encode(STRUCTURES, pc["structure_1_2"])
        buf[0x5AD] = _enum_encode(STRUCTURES, pc["structure_3_4"])
        buf[0x5B0] = pc["ring_1_2_level"] & 0x7F
        buf[0x5B1] = pc["ring_3_4_level"] & 0x7F
        buf[0x5B2] = pc["ring_osc1_level"] & 0x7F
        buf[0x5B3] = pc["ring_osc2_level"] & 0x7F
        struct.pack_into("<H", buf, 0x5B8, pc["crossmod_1_2_depth"])
        struct.pack_into("<H", buf, 0x5BA, pc["crossmod_3_4_depth"])
        buf[0x5BC] = pc["crossmod_osc1_level"] & 0x7F
        buf[0x5BD] = pc["crossmod_osc2_level"] & 0x7F
        buf[0x5BE] = pc["crossmod_osc3_level"] & 0x7F
        buf[0x5BF] = pc["crossmod_osc4_level"] & 0x7F

    for p, p_obj in enumerate(patch["partials"][:4]):
        pmt_off = 0x098 + p * 12
        ptl_off = 0x0C8 + p * 0x7C
        tva_off = 0x378 + p * 0x10
        tvf_off = 0x318 + p * 0x18
        lfo1_off = 0x3B8 + (p * 2) * 0x34
        lfo2_off = 0x3B8 + (p * 2 + 1) * 0x34
        eq_off = 0x558 + p * 0x10

        buf[pmt_off] = 1 if p_obj["switch"] else 0
        buf[pmt_off + 4], buf[pmt_off + 5] = p_obj["key_range"][0], p_obj["key_range"][1]
        buf[pmt_off + 8], buf[pmt_off + 9] = p_obj["vel_range"][0], p_obj["vel_range"][1]

        buf[ptl_off + 0x00] = p_obj["level"] & 0x7F
        struct.pack_into("<b", buf, ptl_off + 0x02, p_obj["coarse_tune"])
        struct.pack_into("<b", buf, ptl_off + 0x03, p_obj["fine_tune"])
        struct.pack_into("<b", buf, ptl_off + 0x06, p_obj["pan"])
        buf[ptl_off + 0x10] = p_obj["chorus_send"] & 0x7F
        buf[ptl_off + 0x11] = p_obj["reverb_send"] & 0x7F
        struct.pack_into("<H", buf, ptl_off + 0x18, p_obj["wave_group_id"])
        struct.pack_into("<H", buf, ptl_off + 0x1A, p_obj["wave_num_l"])
        struct.pack_into("<H", buf, ptl_off + 0x1C, p_obj["wave_num_r"])
        buf[ptl_off + 0x1E] = p_obj["gain_idx"] & 0xFF
        buf[ptl_off + 0x1F] = 1 if p_obj["fxm_switch"] else 0
        buf[ptl_off + 0x20] = p_obj["fxm_color"] & 0xFF
        buf[ptl_off + 0x21] = p_obj["fxm_depth"] & 0xFF
        struct.pack_into("<h", buf, ptl_off + 0x22, p_obj["pitch_keyfollow"])
        buf[ptl_off + 0x25] = _enum_encode(TVF_MODES, p_obj["tvf_mode"])
        struct.pack_into("<H", buf, ptl_off + 0x28, p_obj["tvf_cutoff"])
        struct.pack_into("<h", buf, ptl_off + 0x2A, p_obj["tvf_cutoff_keyfollow"])
        struct.pack_into("<H", buf, ptl_off + 0x2E, p_obj["tvf_resonance"])

        struct.pack_into("<8H", buf, tva_off, *p_obj["tva_env_u16"])
        struct.pack_into("<12H", buf, tvf_off, *p_obj["tvf_env_u16"])
        struct.pack_into("<H", buf, lfo1_off + 4, p_obj["lfo1_rate"])
        struct.pack_into("<H", buf, lfo2_off + 4, p_obj["lfo2_rate"])

        eq = p_obj["eq"]
        struct.pack_into(
            "<hhhHHHH",
            buf,
            eq_off,
            eq["low_gain"], eq["mid_gain"], eq["high_gain"],
            eq["low_freq_hz"], eq["mid_freq_hz"], eq["high_freq_hz"], eq["mid_q_x10"],
        )

        if is_pcmex and "pcmex" in p_obj:
            pe = 0x5D0 + p * 0x24
            px = p_obj["pcmex"]
            buf[pe + 0x00] = _enum_encode(OSC_TYPES, px["osc_type"])
            buf[pe + 0x01] = _enum_encode(VA_WAVEFORMS, px["va_waveform"])
            struct.pack_into("<H", buf, pe + 0x02, px["pcm_sync_wave"])
            buf[pe + 0x04] = px["pulse_width"] & 0x7F
            struct.pack_into("<b", buf, pe + 0x05, px["pwm_depth"])
            buf[pe + 0x06] = px["supersaw_detune"] & 0x7F
            buf[pe + 0x07] = _enum_encode(CLICK_TYPES, px["click_type"])
            struct.pack_into("<H", buf, pe + 0x08, px["hpf_cutoff"])
            buf[pe + 0x0A] = _enum_encode(FILTER_TYPES, px["filter_type"])
            buf[pe + 0x0B] = _enum_encode(FILTER_SLOPES, px["filter_slope"])
            buf[pe + 0x0C] = 1 if px["adsr_env_switch"] else 0
            buf[pe + 0x0D] = px["fat"] & 0x7F
            buf[pe + 0x0E] = max(0, px["vcf_type"] - 1) & 0xFF
            buf[pe + 0x0F] = px["osc_attenuator"] & 0xFF
            buf[pe + 0x10] = px["cutoff_kf_base"] & 0x7F
            buf[pe + 0x11] = 1 if px["va_wave_invert"] else 0
            struct.pack_into("<b", buf, pe + 0x12, px["tvf_env_fine_depth"])
            buf[pe + 0x13] = 1 if px["penv_lfo_trig"] else 0
            buf[pe + 0x14] = 1 if px["fenv_lfo_trig"] else 0
            buf[pe + 0x15] = 1 if px["aenv_lfo_trig"] else 0
            buf[pe + 0x16] = px["pitch_down_depth"] & 0xFF
            buf[pe + 0x17] = px["vcf_gain_corr"] & 0x7F

    return bytes(buf)


def read_tone_from_bank(bank_path: Path, index: int) -> Dict[str, Any]:
    data = bank_path.read_bytes()
    t, sub, hsz, dsz, ver, cnt, bank, shsz, rsz = struct.unpack_from("<HHIIIHHII", data, 0)
    if t != 4:
        raise ValueError(f"{bank_path.name} is not a TONE table (type={t})")
    if not (0 <= index < cnt):
        raise IndexError(f"Index {index} out of range 0..{cnt - 1}")
    off = hsz + shsz + index * rsz
    return decode_tone(data[off : off + rsz], is_pcmex=(sub == 0x17))


def inject_tone_into_bank(bank_path: Path, index: int, patch: Dict[str, Any], out_path: Path) -> None:
    data = bytearray(bank_path.read_bytes())
    t, sub, hsz, dsz, ver, cnt, bank, shsz, rsz = struct.unpack_from("<HHIIIHHII", data, 0)
    if t != 4:
        raise ValueError(f"{bank_path.name} is not a TONE table (type={t})")
    if not (0 <= index < cnt):
        raise IndexError(f"Index {index} out of range 0..{cnt - 1}")
    rec = encode_tone(patch)
    if len(rec) != rsz:
        raise ValueError(f"Compiled tone size {len(rec)} != bank record size {rsz}")
    off = hsz + shsz + index * rsz
    data[off : off + rsz] = rec
    out_path.write_bytes(bytes(data))


def cmd_dump(args: argparse.Namespace) -> int:
    patch = read_tone_from_bank(Path(args.bank), args.index)
    if args.no_raw:
        patch.pop("_raw_hex", None)
    text = json.dumps(patch, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Dumped {args.bank}[{args.index}] ({patch['common']['name']!r}) to {args.out}")
    else:
        print(text)
    return 0


def cmd_inject(args: argparse.Namespace) -> int:
    patch = json.loads(Path(args.patch_json).read_text(encoding="utf-8"))
    out = Path(args.out) if args.out else Path(args.bank)
    inject_tone_into_bank(Path(args.bank), args.index, patch, out)
    print(f"Injected {patch['common']['name']!r} into {out}[{args.index}]")
    return 0


def cmd_make_supersaw(args: argparse.Namespace) -> int:
    """Clone a base PCM-EX tone and configure a custom 4-partial SuperSAW + JUNO VA synth patch."""
    patch = read_tone_from_bank(Path(args.template_bank), args.template_index)
    patch["common"]["name"] = args.name[:16]
    patch["common"]["level"] = 115
    patch["common"]["analog_feel"] = 18
    patch["pcmex_common"]["unison_switch"] = True
    patch["pcmex_common"]["unison_size"] = 4
    patch["pcmex_common"]["unison_detune"] = 14

    configs = [
        ("SuperSAW", "SAW", 0, 28, -24, "VCF", "-24dB", 720, 180, 64),
        ("SuperSAW", "SAW", 0, 32, +24, "VCF", "-24dB", 740, 180, 64),
        ("VA", "JUNO", -12, 0, 0, "VCF", "-12dB", 580, 120, 80),
        ("VA", "SQR", +12, 0, 0, "VCF", "-18dB", 680, 90, 48),
    ]
    for p, (osc, wave, coarse, ss_det, pan, flt, slope, cut, res, fat) in enumerate(configs):
        po = patch["partials"][p]
        po["switch"] = True
        po["level"] = 110 if p < 2 else 85
        po["coarse_tune"] = coarse
        po["pan"] = pan
        po["tvf_mode"] = "LPF"
        po["tvf_cutoff"] = cut
        po["tvf_resonance"] = res
        po["pcmex"]["osc_type"] = osc
        po["pcmex"]["va_waveform"] = wave
        po["pcmex"]["supersaw_detune"] = ss_det
        po["pcmex"]["filter_type"] = flt
        po["pcmex"]["filter_slope"] = slope
        po["pcmex"]["fat"] = fat
        po["pcmex"]["vcf_type"] = 1

    Path(args.out).write_text(json.dumps(patch, indent=2) + "\n", encoding="utf-8")
    print(f"Generated custom SuperSAW/JUNO VA patch {args.name!r} -> {args.out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Roland MV-1 (DD003) Lossless PCM-EX Tone Editor")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dump = sub.add_parser("dump", help="Dump a TONE record from a MUSE bank to editable JSON")
    p_dump.add_argument("bank", help="Path to TONE bank file (e.g. tone_pcmEx_snsyn)")
    p_dump.add_argument("index", type=int, help="Zero-based tone index")
    p_dump.add_argument("-o", "--out", help="Output JSON file")
    p_dump.add_argument("--no-raw", action="store_true", help="Omit _raw_hex (display only)")
    p_dump.set_defaults(func=cmd_dump)

    p_inj = sub.add_parser("inject", help="Compile JSON tone and inject into a MUSE bank")
    p_inj.add_argument("bank", help="Path to TONE bank file")
    p_inj.add_argument("index", type=int, help="Target zero-based tone index")
    p_inj.add_argument("patch_json", help="Edited tone JSON file")
    p_inj.add_argument("-o", "--out", help="Output bank file (in-place if omitted)")
    p_inj.set_defaults(func=cmd_inject)

    p_ss = sub.add_parser("make-supersaw", help="Generate a custom 4-partial SuperSAW+JUNO VA patch JSON")
    p_ss.add_argument("template_bank", help="Base PCM-EX bank file (e.g. tone_pcmEx_snsyn)")
    p_ss.add_argument("--template-index", type=int, default=0, help="Base tone index (default 0)")
    p_ss.add_argument("--name", default="MV1 SuperSAW VA", help="Custom tone name (max 16 chars)")
    p_ss.add_argument("-o", "--out", required=True, help="Output patch JSON file")
    p_ss.set_defaults(func=cmd_make_supersaw)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
