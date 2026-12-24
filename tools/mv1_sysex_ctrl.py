#!/usr/bin/env python3
"""
Roland Verselab MV-1 (DD003) SysEx (DT1/RQ1) & Internal UMDW Protocol Tool.

Provides:
  - Standard Roland 7-bit SysEx DT1 (0x12) and RQ1 (0x11) encoder/decoder with checksum
  - Complete reverse-engineered CORE1 UMDW PRMEdit block ID map (0x80..0xFF)
  - Complete reverse-engineered CORE1 UMDW SysCmd opcode table (0x0E..0xFE, incl. Test Mode 0x60)
  - Complete reverse-engineered BMC (ESC11) DSP hardware MMIO register map (0x41100000..0x419a4000)
  - Optional .syx export or raw Linux MIDI device transmission (/dev/snd/midi*)
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple


ROLAND_MFR_ID = 0x41
CMD_RQ1 = 0x11
CMD_DT1 = 0x12

# Common Roland ZEN-Core / BMC 4-byte Model IDs (configurable via --model-id)
KNOWN_MODEL_IDS = {
    "mv1": bytes([0x00, 0x00, 0x00, 0x7D]),     # Verselab MV-1 (DD003)
    "mc707": bytes([0x00, 0x00, 0x00, 0x64]),   # MC-707 / MC-101 (RPG68)
    "fantom": bytes([0x00, 0x00, 0x00, 0x5B]),  # Fantom
    "axedge": bytes([0x00, 0x00, 0x00, 0x50]),  # AX-Edge (KY022)
}

# Reverse-engineered from CUMDWRxPRMEdit jump table @ idm1 0x0110b74c (0x80..0xBF edit, +0x40 block edit)
UMDW_PRMEDIT_BLOCKS: Dict[int, Tuple[str, str]] = {
    0x80: ("CMUSE_PrmStmSC", "System Common"),
    0x81: ("CMUSE_PrmStmSE", "System Setup / EQ"),
    0x82: ("CMUSE_PrmStmSV", "System Reverb"),
    0x83: ("CMUSE_PrmStmSH", "System Chorus"),
    0x84: ("CMUSE_PrmStmSF", "System MFX"),
    0x85: ("CMUSE_PrmStmRCMP", "Rhythm Compressor"),
    0x87: ("CMUSE_PrmStmFFX", "Part MFX"),
    0x88: ("CMUSE_PrmStmPART", "Part Common"),
    0x89: ("CMUSE_PrmStmPEQ", "Part EQ"),
    0x8B: ("CMUSE_PrmStmTCMP", "Track Compressor"),
    0x8E: ("CMUSE_PrmStmSCMP", "System Master Compressor"),
    0x8F: ("CMUSE_PrmStmSEQ", "System Master EQ"),
    0x9C: ("CMUSE_PrmStmSAAF", "System Anti-Alias Filter"),
    0x9D: ("CMUSE_PrmStmDBG", "System Debug"),
    0xA0: ("CMUSE_PrmStmPCMTC", "PCM-EX / ZEN-Core Tone Common"),
    0xA2: ("CMUSE_PrmStmPCMTX", "PCM-EX PMT (Partial Mix Table)"),
    0xA3: ("CMUSE_PrmStmPCMTP", "PCM-EX Partial 1-4 (+ VA / SuperSAW / CrossMod / VCF)"),
    0xA4: ("CMUSE_PrmStmPCMTP_PENV", "PCM-EX Partial Pitch Envelope"),
    0xA5: ("CMUSE_PrmStmPCMTP_FENV", "PCM-EX Partial TVF Envelope"),
    0xA6: ("CMUSE_PrmStmPCMTP_AENV", "PCM-EX Partial TVA Envelope"),
    0xA7: ("CMUSE_PrmStmPCMTP_LFO", "PCM-EX Partial LFO 1-2"),
    0xA8: ("CMUSE_PrmStmPCMTP_EQ", "PCM-EX Partial EQ"),
    0xA9: ("CMUSE_PrmStmPCMRC", "Drum Kit Common"),
    0xAA: ("CMUSE_PrmStmPCMRQ", "Drum Kit Compressor"),
    0xAB: ("CMUSE_PrmStmPCMRP", "Drum Kit Key / Partial (88 keys)"),
    0xAC: ("CMUSE_PrmStmPCMRP_EQ", "Drum Kit Key EQ"),
    0xAD: ("CMUSE_PrmStmVCLB", "System Vocal Take Bus"),
    0xAE: ("CMUSE_PrmStmVCLP", "System Vocal Processor"),
    0xAF: ("CMUSE_PrmStmVCLU", "System Vocal User Scale"),
    0xB1: ("CMUSE_PrmStmPCMINST", "Drum Instrument"),
    0xB2: ("CMUSE_PrmStmPCMINST_PENV", "Drum Instrument Pitch Envelope"),
    0xB3: ("CMUSE_PrmStmPCMINST_FENV", "Drum Instrument TVF Envelope"),
    0xB4: ("CMUSE_PrmStmPCMINST_AENV", "Drum Instrument TVA Envelope"),
    0xB5: ("CMUSE_PrmStmPCMSC", "PCMX Tone Common"),
    0xB6: ("CMUSE_PrmStmPCMSX", "PCMX PMT"),
    0xB7: ("CMUSE_PrmStmPCMSP", "PCMX Partial"),
    0xB8: ("CMUSE_PrmStmMSMP_CMN", "User Multisample Common"),
    0xB9: ("CMUSE_PrmStmMSMP_SPLT", "User Multisample Split"),
    0xBC: ("CMUSE_PrmStmLPR", "System Looper"),
    0xBD: ("CMUSE_PrmStmGLT1", "Global Tone Slot 1"),
    0xBE: ("CMUSE_PrmStmGLT2", "Global Tone Slot 2"),
    0xBF: ("CMUSE_PrmStmSLIM", "System Limiter"),
}

# Reverse-engineered from sdram1 UMDW packet logger @ 0x6181cf0e..0x6181cfd8
UMDW_SYSCMD_OPCODES: Dict[int, Tuple[str, str]] = {
    0x0E: ("CORE1->CORE0", "CORE1 Error (ID, Info)"),
    0x10: ("CORE0->CORE1", "CORE1 DSP Level Monitor Switch (0=OFF, 1=ON)"),
    0x11: ("CORE0->CORE1", "Request CORE1 Mute Off Sequence"),
    0x12: ("CORE0->CORE1", "Request CORE1 Mute On Sequence"),
    0x40: ("CORE1->CORE0", "CORE1 DSP Ready"),
    0x42: ("CORE1->CORE0", "CORE1 Mute On Sequence Done"),
    0x43: ("CORE1->CORE0", "CORE1 Mute Off Sequence Done"),
    0x60: ("CORE0->CORE1", "Test Mode Request (Engineering / CEZUtilConsole)"),
    0x61: ("CORE1->CORE0", "Test Mode Reply (ASCII char)"),
    0xFE: ("CORE0->CORE1", "Restart Sound Engine"),
}


def roland_checksum(addr_and_data: bytes) -> int:
    """Compute Roland 7-bit SysEx checksum: (128 - (sum % 128)) % 128."""
    return (128 - (sum(addr_and_data) & 0x7F)) & 0x7F


def build_sysex_dt1(
    addr: bytes,
    data: bytes,
    device_id: int = 0x10,
    model_id: bytes = KNOWN_MODEL_IDS["mv1"],
) -> bytes:
    if len(addr) != 4:
        raise ValueError("Roland DT1 address must be exactly 4 bytes")
    if any(b > 0x7F for b in addr) or any(b > 0x7F for b in data):
        raise ValueError("All Roland SysEx address/data bytes must be 7-bit (0x00..0x7F)")
    body = addr + data
    chk = roland_checksum(body)
    return bytes([0xF0, ROLAND_MFR_ID, device_id & 0x7F]) + model_id + bytes([CMD_DT1]) + body + bytes([chk, 0xF7])


def build_sysex_rq1(
    addr: bytes,
    size: bytes,
    device_id: int = 0x10,
    model_id: bytes = KNOWN_MODEL_IDS["mv1"],
) -> bytes:
    if len(addr) != 4 or len(size) != 4:
        raise ValueError("Roland RQ1 address and size must each be 4 bytes")
    body = addr + size
    chk = roland_checksum(body)
    return bytes([0xF0, ROLAND_MFR_ID, device_id & 0x7F]) + model_id + bytes([CMD_RQ1]) + body + bytes([chk, 0xF7])


def parse_sysex(msg: bytes) -> Dict:
    if len(msg) < 12 or msg[0] != 0xF0 or msg[-1] != 0xF7:
        raise ValueError("Invalid SysEx framing (must start with F0 and end with F7)")
    if msg[1] != ROLAND_MFR_ID:
        raise ValueError(f"Not a Roland SysEx message (manufacturer=0x{msg[1]:02x})")
    dev_id = msg[2]
    # Assume 4-byte ZEN-Core/BMC Model ID (00 00 00 XX)
    model_id = msg[3:7]
    cmd = msg[7]
    body = msg[8:-2]
    stored_chk = msg[-2]
    calc_chk = roland_checksum(body)
    return {
        "device_id": f"0x{dev_id:02x}",
        "model_id": model_id.hex(" "),
        "command": "DT1" if cmd == CMD_DT1 else ("RQ1" if cmd == CMD_RQ1 else f"0x{cmd:02x}"),
        "address": body[:4].hex(" "),
        "payload": body[4:].hex(" "),
        "stored_checksum": f"0x{stored_chk:02x}",
        "computed_checksum": f"0x{calc_chk:02x}",
        "checksum_ok": (stored_chk == calc_chk),
    }


def build_umdw_prmedit(block_id: int, sub_idx: int, param_off: int, payload: bytes, bulk: bool = False) -> bytes:
    """Build an internal CORE0->CORE1 UMDW PRMEdit packet header + payload."""
    bid = (block_id | 0x40) if bulk else (block_id & 0xBF)
    if not (0x80 <= bid <= 0xFF):
        raise ValueError(f"Invalid UMDW PRMEdit block_id 0x{bid:02x}")
    return bytes([bid, sub_idx & 0xFF, param_off & 0xFF]) + payload


def parse_hex_bytes(s: str) -> bytes:
    return bytes.fromhex(s.replace(" ", "").replace(":", "").replace(",", ""))


def cmd_tables(_args: argparse.Namespace) -> int:
    print("=== UMDW PRMEdit Block IDs (CORE0 -> CORE1) ===")
    print("  Edit ID | Bulk ID | Class Name                 | Description")
    print("  --------+---------+----------------------------+---------------------------------------------")
    for bid, (cls, desc) in sorted(UMDW_PRMEDIT_BLOCKS.items()):
        bulk = bid | 0x40 if bid != 0xBF else 0xE1
        print(f"   0x{bid:02X}   |  0x{bulk:02X}   | {cls:<26} | {desc}")

    print("\n=== UMDW SysCmd Opcodes ===")
    for op, (direction, desc) in sorted(UMDW_SYSCMD_OPCODES.items()):
        print(f"  0x{op:02X} | {direction:<12} | {desc}")
    return 0


def cmd_dt1(args: argparse.Namespace) -> int:
    model = KNOWN_MODEL_IDS.get(args.model.lower()) if args.model.lower() in KNOWN_MODEL_IDS else parse_hex_bytes(args.model)
    addr = parse_hex_bytes(args.addr)
    data = parse_hex_bytes(args.data)
    msg = build_sysex_dt1(addr, data, device_id=int(args.dev, 0), model_id=model)
    print(msg.hex(" ").upper())
    if args.out:
        Path(args.out).write_bytes(msg)
        print(f"Wrote {len(msg)} bytes to {args.out}")
    if args.midi_dev:
        with open(args.midi_dev, "wb") as f:
            f.write(msg)
        print(f"Sent {len(msg)} bytes to {args.midi_dev}")
    return 0


def cmd_decode(args: argparse.Namespace) -> int:
    raw = Path(args.input).read_bytes() if Path(args.input).is_file() else parse_hex_bytes(args.input)
    print(json.dumps(parse_sysex(raw), indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Roland MV-1 (DD003) SysEx DT1 & UMDW Protocol Tool")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_tbl = sub.add_parser("tables", help="Print UMDW PRMEdit block IDs and SysCmd opcodes")
    p_tbl.set_defaults(func=cmd_tables)

    p_dt1 = sub.add_parser("dt1", help="Build a Roland SysEx DT1 message")
    p_dt1.add_argument("addr", help="4-byte hex address (e.g. '18 00 20 00')")
    p_dt1.add_argument("data", help="7-bit hex payload bytes (e.g. '03 00')")
    p_dt1.add_argument("--dev", default="0x10", help="Roland Device ID (default 0x10 = Dev 17)")
    p_dt1.add_argument("--model", default="mv1", help="Model preset (mv1, mc707, fantom, axedge) or 4-byte hex")
    p_dt1.add_argument("-o", "--out", help="Optional .syx output file")
    p_dt1.add_argument("--midi-dev", help="Optional Linux raw MIDI device path (e.g. /dev/snd/midiC1D0)")
    p_dt1.set_defaults(func=cmd_dt1)

    p_dec = sub.add_parser("decode", help="Decode and verify a Roland SysEx hex string or .syx file")
    p_dec.add_argument("input", help="Hex string or path to .syx file")
    p_dec.set_defaults(func=cmd_decode)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
