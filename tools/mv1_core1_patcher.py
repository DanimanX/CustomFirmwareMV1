#!/usr/bin/env python3
"""
Roland Verselab MV-1 (DD003) CORE1 (ARMv7-M Thumb-2) Patch & Code-Cave Helper.

Enables safe, deterministic patching of plaintext DD003_C1A binaries (idm1.bin @ 0x01100000
and sdram1.bin @ 0x61800000):
  - Inspects available free SDRAM code-cave space inside DD003_C1A_up.bin (~300 KB available)
  - Encodes exact ARMv7-M Thumb-2 BL and B.W branch instructions with range verification
  - Applies declarative JSON patch manifests with pre-patch original-byte verification
  - Supports --dry-run mode for safe validation prior to repacking with mv1_fw_tool.py
"""

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Dict, Tuple


IDM_BASE = 0x01100000
SDRAM_BASE = 0x61800000
C1A_PARTITION_SIZE = 0x3FFF60
C1A_FOOTER_LEN = 52
C1A_QSPI_BASE = 0x20


def encode_thumb2_branch(src_va: int, dst_va: int, link: bool = True) -> bytes:
    """
    Encode an ARMv7-M 32-bit Thumb-2 BL (link=True) or B.W (link=False) instruction.
    Range: +-16 MB (signed 25-bit even offset from src_va + 4).
    """
    src = src_va & ~1
    dst = dst_va & ~1
    offset = dst - (src + 4)
    if offset & 1:
        raise ValueError("Target address must be 2-byte aligned")
    if not (-(1 << 24) <= offset < (1 << 24)):
        raise ValueError(f"Branch target 0x{dst:08x} out of +/-16MB range from 0x{src:08x} (offset={offset})")

    S = (offset >> 24) & 1
    I1 = (offset >> 23) & 1
    I2 = (offset >> 22) & 1
    imm10 = (offset >> 12) & 0x3FF
    imm11 = (offset >> 1) & 0x7FF

    J1 = (~(I1 ^ S)) & 1
    J2 = (~(I2 ^ S)) & 1

    hw1 = 0xF000 | (S << 10) | imm10
    hw2 = (0xD000 if link else 0x9000) | (J1 << 13) | (J2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def decode_thumb2_branch(src_va: int, raw: bytes) -> Tuple[str, int]:
    """Decode a 4-byte Thumb-2 BL or B.W instruction back to (mnemonic, target_va)."""
    if len(raw) != 4:
        raise ValueError("Thumb-2 branch must be exactly 4 bytes")
    hw1, hw2 = struct.unpack("<HH", raw)
    if (hw1 & 0xF800) != 0xF000:
        raise ValueError("Not a Thumb-2 branch instruction")
    if (hw2 & 0xD000) == 0xD000:
        mnem = "BL"
    elif (hw2 & 0xD000) == 0x9000:
        mnem = "B.W"
    else:
        raise ValueError("Not an unconditional BL or B.W instruction")

    S = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    J1 = (hw2 >> 13) & 1
    J2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7FF
    I1 = (~(J1 ^ S)) & 1
    I2 = (~(J2 ^ S)) & 1
    imm25 = (S << 24) | (I1 << 23) | (I2 << 22) | (imm10 << 12) | (imm11 << 1)
    if S:
        imm25 -= 1 << 25
    target = ((src_va & ~1) + 4 + imm25) & 0xFFFFFFFF
    return mnem, target


def locate_target_file(va: int, idm_len: int, sdram_len: int) -> Tuple[str, int]:
    raw_va = va & ~1
    if IDM_BASE <= raw_va < IDM_BASE + idm_len:
        return "idm1.bin", raw_va - IDM_BASE
    if SDRAM_BASE <= raw_va < SDRAM_BASE + sdram_len:
        return "sdram1.bin", raw_va - SDRAM_BASE
    raise ValueError(f"VA 0x{va:08x} is outside idm1.bin and sdram1.bin")


def cmd_info(args: argparse.Namespace) -> int:
    c1a_dir = Path(args.c1a_dir)
    idm_sz = (c1a_dir / "idm1.bin").stat().st_size
    sdram_sz = (c1a_dir / "sdram1.bin").stat().st_size
    # In stock DD003_C1A_up.bin, sdram1.bin starts at QSPI offset 0x3e000 (+0x20 header = 0x3e020)
    sdram_end_in_part = C1A_QSPI_BASE + 0x3E000 + sdram_sz
    max_part_end = C1A_PARTITION_SIZE - C1A_FOOTER_LEN
    free_flash_tail = max_part_end - sdram_end_in_part
    cave_va = (SDRAM_BASE + sdram_sz + 0xF) & ~0xF
    print(f"idm1.bin   : VA 0x{IDM_BASE:08x} .. 0x{IDM_BASE + idm_sz:08x} ({idm_sz:,} bytes)")
    print(f"sdram1.bin : VA 0x{SDRAM_BASE:08x} .. 0x{SDRAM_BASE + sdram_sz:08x} ({sdram_sz:,} bytes)")
    print(f"Recommended SDRAM code-cave append VA : 0x{cave_va:08x}")
    print(f"Available free tail in DD003_C1A QSPI : {free_flash_tail:,} bytes (0x{free_flash_tail:x})")
    print(f"SDRAM heap starts at                  : 0x61c00000 (0x{0x61c00000 - cave_va:x} bytes below heap)")
    return 0


def cmd_branch(args: argparse.Namespace) -> int:
    src = int(args.src, 0)
    dst = int(args.dst, 0)
    link = not args.no_link
    enc = encode_thumb2_branch(src, dst, link=link)
    mnem, dec_dst = decode_thumb2_branch(src, enc)
    print(f"{mnem} 0x{src:08x} -> 0x{dec_dst:08x} : {enc.hex(' ').upper()}")
    return 0


def apply_patch_spec(c1a_dir: Path, spec: Dict, dry_run: bool = False) -> Dict:
    idm_path = c1a_dir / "idm1.bin"
    sdram_path = c1a_dir / "sdram1.bin"
    buffers = {
        "idm1.bin": bytearray(idm_path.read_bytes()),
        "sdram1.bin": bytearray(sdram_path.read_bytes()),
    }
    report = {"applied_caves": [], "applied_hooks": [], "dry_run": dry_run}

    # 1. Optional code caves appended to sdram1.bin
    for cave in spec.get("code_caves", []):
        target_va = int(cave["va"], 0)
        payload = bytes.fromhex(cave["bytes"].replace(" ", ""))
        needed_end = (target_va - SDRAM_BASE) + len(payload)
        if target_va < SDRAM_BASE + len(buffers["sdram1.bin"]):
            raise ValueError(f"Code cave VA 0x{target_va:08x} overlaps existing sdram1.bin")
        if target_va + len(payload) > 0x61BF0000:
            raise ValueError(f"Code cave VA 0x{target_va:08x} exceeds safe SDRAM code space")
        if needed_end > len(buffers["sdram1.bin"]):
            buffers["sdram1.bin"].extend(b"\x00" * (needed_end - len(buffers["sdram1.bin"])))
        off = target_va - SDRAM_BASE
        buffers["sdram1.bin"][off : off + len(payload)] = payload
        report["applied_caves"].append({"name": cave.get("name", "cave"), "va": f"0x{target_va:08x}", "size": len(payload)})

    # 2. Inline hooks / byte patches with mandatory expected-byte check
    for patch in spec.get("patches", []):
        va = int(patch["va"], 0)
        fname, off = locate_target_file(va, len(buffers["idm1.bin"]), len(buffers["sdram1.bin"]))
        buf = buffers[fname]
        expected = bytes.fromhex(patch["expected_bytes"].replace(" ", ""))
        actual = bytes(buf[off : off + len(expected)])
        if actual != expected:
            raise ValueError(
                f"Pre-patch verification failed for {patch.get('name', hex(va))} at 0x{va:08x}: "
                f"expected {expected.hex()}, found {actual.hex()}"
            )
        if "branch_to" in patch:
            new_bytes = encode_thumb2_branch(va, int(patch["branch_to"], 0), link=patch.get("link", True))
        else:
            new_bytes = bytes.fromhex(patch["new_bytes"].replace(" ", ""))
        if len(new_bytes) != len(expected):
            raise ValueError(f"Patch length mismatch at 0x{va:08x}: new={len(new_bytes)} vs expected={len(expected)}")
        buf[off : off + len(new_bytes)] = new_bytes
        report["applied_hooks"].append({
            "name": patch.get("name", hex(va)),
            "file": fname,
            "va": f"0x{va:08x}",
            "old": expected.hex(),
            "new": new_bytes.hex(),
        })

    if not dry_run:
        idm_path.write_bytes(bytes(buffers["idm1.bin"]))
        sdram_path.write_bytes(bytes(buffers["sdram1.bin"]))
    return report


def cmd_apply(args: argparse.Namespace) -> int:
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    report = apply_patch_spec(Path(args.c1a_dir), spec, dry_run=args.dry_run)
    print(json.dumps(report, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Roland MV-1 (DD003) CORE1 ARMv7-M Patcher")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="Show CORE1 binary ranges and free SDRAM code-cave space")
    p_info.add_argument("c1a_dir", help="Directory containing idm1.bin and sdram1.bin")
    p_info.set_defaults(func=cmd_info)

    p_br = sub.add_parser("branch", help="Encode an ARMv7-M Thumb-2 BL / B.W branch instruction")
    p_br.add_argument("src", help="Source instruction VA (hex)")
    p_br.add_argument("dst", help="Destination target VA (hex)")
    p_br.add_argument("--no-link", action="store_true", help="Encode B.W instead of BL")
    p_br.set_defaults(func=cmd_branch)

    p_ap = sub.add_parser("apply", help="Apply a JSON patch specification to CORE1 binaries")
    p_ap.add_argument("c1a_dir", help="Directory containing idm1.bin and sdram1.bin")
    p_ap.add_argument("spec", help="Path to JSON patch spec file")
    p_ap.add_argument("--dry-run", action="store_true", help="Verify without modifying files on disk")
    p_ap.set_defaults(func=cmd_apply)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
