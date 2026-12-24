#!/usr/bin/env python3
"""
Roland Verselab MV-1 (DD003) MUSE Sound Bank Parser & Inspector.

Parses all plaintext MUSE tables found in DD003_C0C (Presets) and DD003_C1C (Wave/Sample metadata):
  - Type 1 (sub 0x11): WPF  - Wave Parameter File (36 bytes/record)
  - Type 2 (sub 0x20): SPF  - Sample/Multisample Parameter File (272 bytes/record)
  - Type 3 (sub 0x12): INST - Drum Instrument File (216 bytes/record)
  - Type 4 (sub 0x14): TONE - PCMX Tone File (1432 bytes/record)
  - Type 4 (sub 0x17): TONE - PCM-EX / ZEN-Core Tone File (1632 bytes/record)
  - Type 5 (sub 0x12): KIT  - Drum Kit File (3328 bytes/record)
  - Concatenated multi-table files (e.g. metronome.bin = INST + KIT)
"""

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List


TABLE_TYPE_NAMES = {
    1: "WPF",
    2: "SPF",
    3: "INST",
    4: "TONE",
    5: "KIT",
}


def decode_ascii(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace").rstrip()


def parse_wpf_record(rec: bytes, index: int) -> Dict[str, Any]:
    w0, w1, start_addr, loop_addr, end_addr = struct.unpack_from("<HHIII", rec, 0x00)
    loop_mode = rec[0x10]
    root_key = rec[0x11]
    fine_flags = struct.unpack_from("<H", rec, 0x12)[0]
    pitch_step = struct.unpack_from("<I", rec, 0x14)[0]
    tune_gain_s16 = struct.unpack_from("<h", rec, 0x18)[0]
    f1a = struct.unpack_from("<H", rec, 0x1A)[0]
    f1c, wrom_flags = struct.unpack_from("<II", rec, 0x1C)
    return {
        "index": index,
        "w0": w0,
        "w1": w1,
        "wrom_chip": (start_addr >> 31) & 1,
        "start_addr": f"0x{start_addr:08x}",
        "loop_addr": f"0x{loop_addr:08x}",
        "end_addr": f"0x{end_addr:08x}",
        "loop_mode": loop_mode,
        "root_key": root_key,
        "fine_flags": f"0x{fine_flags:04x}",
        "pitch_step": f"0x{pitch_step:08x}",
        "fine_offset": tune_gain_s16,
        "wrom_flags": f"0x{wrom_flags:08x}",
    }


def parse_spf_record(rec: bytes, index: int) -> Dict[str, Any]:
    name = decode_ascii(rec[0x00:0x10])
    keymap = list(struct.unpack_from("<128H", rec, 0x10))
    # Compress keymap into note ranges [(low, high, wpf_idx), ...]
    zones = []
    start = 0
    cur = keymap[0]
    for note in range(1, 128):
        if keymap[note] != cur:
            zones.append({"low": start, "high": note - 1, "wpf_index": cur})
            start = note
            cur = keymap[note]
    zones.append({"low": start, "high": 127, "wpf_index": cur})
    return {
        "index": index,
        "name": name,
        "unique_waves": len(set(keymap)),
        "zones": zones,
    }


def parse_inst_record(rec: bytes, index: int) -> Dict[str, Any]:
    name = decode_ascii(rec[0x00:0x10])
    level = rec[0x11]
    orig_key = rec[0x12]
    # 4 WMT velocity layers starting at 0x1e / 0x20 (32-byte stride per WMT layer)
    wmt_layers = []
    for i in range(4):
        base = 0x1E + i * 0x20
        wave_bank = struct.unpack_from("<H", rec, base)[0]
        wave_num_l = struct.unpack_from("<H", rec, base + 2)[0]
        wave_num_r = struct.unpack_from("<H", rec, base + 4)[0]
        if wave_bank or wave_num_l or wave_num_r:
            wmt_layers.append({
                "layer": i + 1,
                "wave_bank": wave_bank,
                "wave_num_l": wave_num_l,
                "wave_num_r": wave_num_r,
            })
    return {
        "index": index,
        "name": name,
        "level": level,
        "orig_key": orig_key,
        "wmt_layers": wmt_layers,
    }


def parse_kit_record(rec: bytes, index: int) -> Dict[str, Any]:
    name = decode_ascii(rec[0x00:0x10])
    kit_level = rec[0x14]
    active_keys = []
    # 88 drum key slots @ 0x00a0 (20 bytes each = 1760 B), MIDI note = 21 + slot
    # followed by 88 per-key EQ slots @ 0x0780 (16 bytes each = 1408 B)
    for slot in range(88):
        off = 0x00A0 + slot * 20
        inst_id = struct.unpack_from("<H", rec, off)[0]
        inst_bank = struct.unpack_from("<H", rec, off + 4)[0]
        level = rec[off + 6]
        pan = struct.unpack_from("<b", rec, off + 8)[0]
        mute_grp = rec[off + 11]
        if inst_id != 0 or inst_bank != 0:
            eq_off = 0x0780 + slot * 16
            low_f, mid_f, high_f, mid_q = struct.unpack_from("<HHHH", rec, eq_off + 6)
            active_keys.append({
                "slot": slot,
                "midi_note": 21 + slot,
                "inst_id": inst_id,
                "inst_bank": inst_bank,
                "level": level,
                "pan": pan,
                "mute_group": mute_grp,
                "eq_freqs_hz": [low_f, mid_f, high_f],
                "eq_mid_q": mid_q / 10.0,
            })
    return {
        "index": index,
        "name": name,
        "level": kit_level,
        "active_key_count": len(active_keys),
        "active_keys": active_keys,
    }


def parse_tone_record(rec: bytes, index: int, is_pcmex: bool) -> Dict[str, Any]:
    name = decode_ascii(rec[0x00:0x10])
    category = rec[0x10]
    level = rec[0x14]
    partials = []
    for p in range(4):
        pmt_off = 0x098 + p * 12
        ptl_sw = rec[pmt_off]
        key_lo, key_hi = rec[pmt_off + 4], rec[pmt_off + 5]
        vel_lo, vel_hi = rec[pmt_off + 8], rec[pmt_off + 9]

        ptl_off = 0x0C8 + p * 0x7C
        ptl_level = rec[ptl_off]
        wave_bank = struct.unpack_from("<H", rec, ptl_off + 0x18)[0]
        wave_num_l = struct.unpack_from("<H", rec, ptl_off + 0x1A)[0]
        wave_num_r = struct.unpack_from("<H", rec, ptl_off + 0x1C)[0]

        eq_off = 0x558 + p * 16
        low_f, mid_f, high_f, mid_q = struct.unpack_from("<HHHH", rec, eq_off + 6)

        p_info: Dict[str, Any] = {
            "partial": p + 1,
            "switch": ptl_sw,
            "level": ptl_level,
            "key_range": [key_lo, key_hi],
            "vel_range": [vel_lo, vel_hi],
            "wave_bank": wave_bank,
            "wave_num_l": wave_num_l,
            "wave_num_r": wave_num_r,
            "eq_freqs_hz": [low_f, mid_f, high_f],
        }
        if is_pcmex and len(rec) >= 0x660:
            # Extension block at 0x598..0x65f (200 bytes = common ext + 4x partial ext)
            p_info["pcmex_ext_present"] = True
        partials.append(p_info)

    return {
        "index": index,
        "name": name,
        "format": "PCM-EX" if is_pcmex else "PCMX",
        "category_id": category,
        "level": level,
        "partials": partials,
    }


def parse_muse_file(path: Path) -> List[Dict[str, Any]]:
    data = path.read_bytes()
    tables = []
    off = 0
    while off + 0x1C <= len(data):
        t, sub, hsz, dsz, ver, cnt, bank, shsz, rsz = struct.unpack_from("<HHIIIHHII", data, off)
        if hsz != 0x10 or shsz != 0x0C or t not in TABLE_TYPE_NAMES:
            break
        records = []
        rec_base = off + hsz + shsz
        for i in range(cnt):
            rec = data[rec_base + i * rsz : rec_base + (i + 1) * rsz]
            if t == 1:
                records.append(parse_wpf_record(rec, i))
            elif t == 2:
                records.append(parse_spf_record(rec, i))
            elif t == 3:
                records.append(parse_inst_record(rec, i))
            elif t == 4:
                records.append(parse_tone_record(rec, i, is_pcmex=(sub == 0x17)))
            elif t == 5:
                records.append(parse_kit_record(rec, i))
        tables.append({
            "file": path.name,
            "type_id": t,
            "type": TABLE_TYPE_NAMES[t],
            "subtype": f"0x{sub:02x}",
            "prm_ver": ver,
            "bank_id": bank,
            "record_size": rsz,
            "count": cnt,
            "records": records,
        })
        off = off + hsz + dsz
        if off + 0x1C <= len(data) and data[off:off + 2] == b"\x00\x00":
            off = (off + 15) & ~15
        elif off + 0x1C > len(data):
            break
    return tables


def cmd_summary(args: argparse.Namespace) -> int:
    target = Path(args.path)
    files = sorted(target.rglob("*")) if target.is_dir() else [target]
    totals = {"TONE": 0, "KIT": 0, "INST": 0, "SPF": 0, "WPF": 0}
    for f in files:
        if not f.is_file() or f.suffix == ".h" or f.name.startswith("wromInfo") or f.name in ("idm1.bin", "sdram1.bin"):
            continue
        tables = parse_muse_file(f)
        if not tables:
            continue
        for tbl in tables:
            totals[tbl["type"]] += tbl["count"]
            sample_names = [r.get("name", f"#{r['index']}") for r in tbl["records"][:3]]
            print(
                f"{f.parent.name}/{f.name:<18} | {tbl['type']:<4} (sub={tbl['subtype']} ver={tbl['prm_ver']:2d} bank={tbl['bank_id']}) "
                f"| {tbl['count']:5d} x {tbl['record_size']:4d} B | e.g. {', '.join(sample_names)}"
            )
    print("\nTotals:", ", ".join(f"{k}={v}" for k, v in totals.items()))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    tables = parse_muse_file(Path(args.file))
    if args.limit:
        for tbl in tables:
            tbl["records"] = tbl["records"][: args.limit]
    text = json.dumps(tables, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(f"Exported {sum(len(t['records']) for t in tables)} records to {args.output}")
    else:
        print(text)
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    q = args.query.lower()
    target = Path(args.path)
    files = sorted(target.rglob("*")) if target.is_dir() else [target]
    hits = 0
    for f in files:
        if not f.is_file() or f.suffix == ".h" or f.name.startswith("wromInfo") or f.name in ("idm1.bin", "sdram1.bin"):
            continue
        for tbl in parse_muse_file(f):
            for rec in tbl["records"]:
                name = rec.get("name", "")
                if q in name.lower():
                    print(f"[{tbl['type']:<4}] {f.name:<18} #{rec['index']:4d}  {name}")
                    hits += 1
    print(f"\nFound {hits} match(es) for {args.query!r}")
    return 0


def cmd_rename(args: argparse.Namespace) -> int:
    """Safely rename a single TONE/KIT/INST/SPF record in-place (preserving exact file size)."""
    path = Path(args.file)
    data = bytearray(path.read_bytes())
    t, sub, hsz, dsz, ver, cnt, bank, shsz, rsz = struct.unpack_from("<HHIIIHHII", data, 0)
    if t not in (2, 3, 4, 5):
        raise ValueError(f"Table type {t} does not have ASCII names")
    if not (0 <= args.index < cnt):
        raise IndexError(f"Index {args.index} out of range (0..{cnt - 1})")
    off = hsz + shsz + args.index * rsz
    old_name = decode_ascii(bytes(data[off : off + 16]))
    pad_byte = b"\x00" if t == 2 else b" "
    new_raw = args.new_name.encode("ascii")[:16].ljust(16, pad_byte)
    data[off : off + 16] = new_raw
    out_path = Path(args.output) if args.output else path
    out_path.write_bytes(bytes(data))
    print(f"Renamed {path.name}[{args.index}]: {old_name!r} -> {decode_ascii(new_raw)!r} (saved to {out_path})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Roland MV-1 (DD003) MUSE Preset/Wave Bank Parser")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sum = sub.add_parser("summary", help="Summarize all MUSE tables in a file or directory")
    p_sum.add_argument("path", help="File or extracted QSPI directory")
    p_sum.set_defaults(func=cmd_summary)

    p_exp = sub.add_parser("export", help="Export parsed records from a MUSE table to JSON")
    p_exp.add_argument("file", help="Path to a MUSE table file")
    p_exp.add_argument("-o", "--output", help="Output JSON file (stdout if omitted)")
    p_exp.add_argument("--limit", type=int, help="Limit number of records per table")
    p_exp.set_defaults(func=cmd_export)

    p_sch = sub.add_parser("search", help="Search tones/kits/insts/multisamples by name")
    p_sch.add_argument("path", help="File or extracted QSPI directory")
    p_sch.add_argument("query", help="Case-insensitive substring query")
    p_sch.set_defaults(func=cmd_search)

    p_ren = sub.add_parser("rename", help="Rename a record inside a MUSE table file")
    p_ren.add_argument("file", help="Path to MUSE table file")
    p_ren.add_argument("index", type=int, help="Zero-based record index")
    p_ren.add_argument("new_name", help="New ASCII name (max 16 chars)")
    p_ren.add_argument("-o", "--output", help="Output path (in-place if omitted)")
    p_ren.set_defaults(func=cmd_rename)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
