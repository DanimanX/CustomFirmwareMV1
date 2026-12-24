#!/usr/bin/env python3
"""
Roland Verselab MV-1 (DD003) Firmware Unpacker, Verifier & Repacker.

Supports:
  - Inspecting MV1_UPA_up.bin (or the distribution .zip)
  - Verifying outer IEEE CRC-32 checksums and inner QSPI uint16-LE checksums
  - Unpacking the POSIX/GNU TAR container and all plaintext QSPI partitions
    (DD003_C0C, DD003_C1A, DD003_C1C) with a manifest.json for exact repacking
  - Repacking modified or unmodified partitions back into a valid MV1_UPA_up.bin
    (bit-for-bit identical SHA-256 round-trip when unmodified)
"""

import argparse
import hashlib
import io
import json
import os
import struct
import sys
import tarfile
import zipfile
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple


QSPI_MAGIC = b"QSPI"
QSPI_BASE_OFFSET = 0x20
QSPI_DIR_OFFSET = 0x30
QSPI_ENTRY_SIZE = 0x20
QSPI_ALIGN = 0x1000
FOOTER_ASCII_LEN = 48
FOOTER_TOTAL_LEN = 52  # 4-byte CRC32 + 48-byte ASCII tag
TAR_BLOCK_SIZE = 10240


def crc32_ieee(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def qspi_checksum16(data: bytes) -> int:
    """16-bit little-endian word sum (zero-padded for odd length) mod 0x10000."""
    if len(data) & 1:
        data = data + b"\x00"
    words = struct.unpack("<" + "H" * (len(data) // 2), data)
    return sum(words) & 0xFFFF


def align_up(value: int, alignment: int = QSPI_ALIGN) -> int:
    return (value + alignment - 1) & ~(alignment - 1)


def parse_partition_footer(data: bytes) -> Tuple[int, int, str]:
    """Return (stored_crc, computed_crc, ascii_tag)."""
    if len(data) < FOOTER_TOTAL_LEN:
        raise ValueError(f"Partition too small ({len(data)} bytes)")
    stored_crc = struct.unpack_from("<I", data, len(data) - FOOTER_TOTAL_LEN)[0]
    computed_crc = crc32_ieee(data[:-FOOTER_TOTAL_LEN])
    ascii_tag = data[-FOOTER_ASCII_LEN:].decode("ascii", errors="replace")
    return stored_crc, computed_crc, ascii_tag


def is_qspi_partition(data: bytes) -> bool:
    return len(data) >= QSPI_DIR_OFFSET and data[QSPI_BASE_OFFSET:QSPI_BASE_OFFSET + 4] == QSPI_MAGIC


def parse_qspi_entries(data: bytes) -> List[Dict]:
    if not is_qspi_partition(data):
        raise ValueError("Not a QSPI partition")
    hdr_total_size = struct.unpack_from("<I", data, 0x00)[0]
    hdr_off, entry_sz, count = struct.unpack_from("<III", data, 0x24)
    if hdr_off != 0x20 or entry_sz != 0x20:
        raise ValueError(f"Unexpected QSPI header fields: hdr_off=0x{hdr_off:x}, entry_sz=0x{entry_sz:x}")
    entries = []
    for i in range(count):
        pos = QSPI_DIR_OFFSET + i * QSPI_ENTRY_SIZE
        raw_name = data[pos:pos + 16]
        name = raw_name.split(b"\x00", 1)[0].decode("ascii", errors="replace")
        f_off, f_size, f_chk, f_pad = struct.unpack_from("<IIII", data, pos + 16)
        payload = data[QSPI_BASE_OFFSET + f_off : QSPI_BASE_OFFSET + f_off + f_size]
        calc_chk = qspi_checksum16(payload)
        entries.append({
            "index": i,
            "name": name,
            "raw_name_hex": raw_name.hex(),
            "offset": f_off,
            "size": f_size,
            "stored_chk": f_chk,
            "computed_chk": calc_chk,
            "chk_ok": (f_chk == calc_chk),
            "pad": f_pad,
            "hdr_total_size": hdr_total_size,
        })
    return entries


def build_qspi_partition(
    entries_spec: List[Dict],
    files_dir: Path,
    total_size: int,
    ascii_tag: str,
) -> bytes:
    """Build a complete QSPI partition image with recomputed entry checksums and outer CRC-32."""
    if len(ascii_tag.encode("ascii")) != FOOTER_ASCII_LEN:
        raise ValueError(f"ASCII footer tag must be exactly {FOOTER_ASCII_LEN} bytes")

    buf = bytearray(total_size)
    hdr_size = total_size - FOOTER_ASCII_LEN
    struct.pack_into("<I", buf, 0x00, hdr_size)
    buf[0x20:0x24] = QSPI_MAGIC
    struct.pack_into("<III", buf, 0x24, 0x20, 0x20, len(entries_spec))

    cursor = QSPI_ALIGN  # relative to QSPI_BASE_OFFSET (0x20)
    for i, spec in enumerate(entries_spec):
        file_path = files_dir / spec["disk_name"]
        payload = file_path.read_bytes()
        chk = qspi_checksum16(payload)

        # Preserve explicit offset if requested and valid, otherwise pack sequentially 4KB-aligned
        rel_off = spec.get("offset")
        if rel_off is None or rel_off < cursor:
            rel_off = align_up(cursor, QSPI_ALIGN)
        abs_start = QSPI_BASE_OFFSET + rel_off
        abs_end = abs_start + len(payload)
        if abs_end > total_size - FOOTER_TOTAL_LEN:
            raise ValueError(
                f"QSPI overflow for {spec['name']}: end 0x{abs_end:x} exceeds limit 0x{total_size - FOOTER_TOTAL_LEN:x}"
            )

        buf[abs_start:abs_end] = payload
        cursor = align_up(rel_off + len(payload), QSPI_ALIGN)

        raw_name = bytes.fromhex(spec["raw_name_hex"]) if "raw_name_hex" in spec else spec["name"].encode("ascii")[:16].ljust(16, b"\x00")
        dir_pos = QSPI_DIR_OFFSET + i * QSPI_ENTRY_SIZE
        buf[dir_pos:dir_pos + 16] = raw_name
        struct.pack_into("<IIII", buf, dir_pos + 16, rel_off, len(payload), chk, spec.get("pad", 0))

    crc = crc32_ieee(bytes(buf[:-FOOTER_TOTAL_LEN]))
    struct.pack_into("<I", buf, total_size - FOOTER_TOTAL_LEN, crc)
    buf[total_size - FOOTER_ASCII_LEN:] = ascii_tag.encode("ascii")
    return bytes(buf)


def load_tar_bytes(input_path: Path) -> bytes:
    """Accept either MV1_UPA_up.bin directly or a .zip containing it."""
    if input_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(input_path, "r") as zf:
            bins = [n for n in zf.namelist() if n.endswith(".bin")]
            if not bins:
                raise ValueError(f"No .bin file found inside {input_path}")
            return zf.read(bins[0])
    return input_path.read_bytes()


def cmd_inspect(args: argparse.Namespace) -> int:
    raw = load_tar_bytes(Path(args.input))
    sha = hashlib.sha256(raw).hexdigest()
    print(f"Container: {args.input} ({len(raw)} bytes, SHA-256={sha})")
    all_ok = True
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
        for member in tf.getmembers():
            data = tf.extractfile(member).read()
            stored_crc, calc_crc, tag = parse_partition_footer(data)
            crc_ok = (stored_crc == calc_crc)
            all_ok = all_ok and crc_ok
            status = "OK" if crc_ok else "CRC MISMATCH"
            kind = "QSPI" if is_qspi_partition(data) else "RAW/App1_Main"
            print(f"\n[{member.name}] size=0x{len(data):x} ({len(data)} B) | type={kind} | CRC32=0x{stored_crc:08x} ({status})")
            print(f"  Footer: {tag!r}")
            if is_qspi_partition(data):
                entries = parse_qspi_entries(data)
                for e in entries:
                    all_ok = all_ok and e["chk_ok"]
                    st = "OK" if e["chk_ok"] else f"MISMATCH(calc=0x{e['computed_chk']:04x})"
                    print(f"    [{e['index']:2d}] {e['name']:<16} off=0x{e['offset']:06x} size=0x{e['size']:06x} ({e['size']:8d} B) chk=0x{e['stored_chk']:04x} {st}")
            elif data[:9] == b"App1_Main":
                load_addr = struct.unpack_from("<I", data, 0x28)[0]
                hdr_off = struct.unpack_from("<I", data, 0x30)[0]
                pay_off = struct.unpack_from("<I", data, 0x40)[0]
                pay_len = struct.unpack_from("<I", data, 0x44)[0]
                print(f"  App1_Main header: load_addr=0x{load_addr:08x}, flash_hdr=0x{hdr_off:08x}, flash_payload=0x{pay_off:08x}, payload_len=0x{pay_len:x}")
    print(f"\nOverall verification: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


def cmd_unpack(args: argparse.Namespace) -> int:
    raw = load_tar_bytes(Path(args.input))
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    parts_dir = out_dir / "partitions"
    qspi_dir = out_dir / "qspi"
    parts_dir.mkdir(exist_ok=True)
    qspi_dir.mkdir(exist_ok=True)

    manifest = {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "tar_total_size": len(raw),
        "partitions": [],
    }

    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
        for member in tf.getmembers():
            data = tf.extractfile(member).read()
            stored_crc, calc_crc, tag = parse_partition_footer(data)
            if stored_crc != calc_crc:
                print(f"WARNING: CRC mismatch on {member.name}: stored=0x{stored_crc:08x} calc=0x{calc_crc:08x}", file=sys.stderr)

            base_name = Path(member.name).name
            part_path = parts_dir / base_name
            part_path.write_bytes(data)

            part_meta = {
                "tar_name": member.name,
                "disk_name": base_name,
                "mode": member.mode,
                "uid": member.uid,
                "gid": member.gid,
                "uname": member.uname,
                "gname": member.gname,
                "mtime": member.mtime,
                "size": len(data),
                "footer_tag": tag,
                "is_qspi": is_qspi_partition(data),
            }

            if part_meta["is_qspi"]:
                sub_name = base_name.replace("_up.bin", "")
                sub_dir = qspi_dir / sub_name
                sub_dir.mkdir(exist_ok=True)
                entries = parse_qspi_entries(data)
                entry_specs = []
                used_names = set()
                for e in entries:
                    disk_name = e["name"] if e["name"] else f"entry_{e['index']:02d}.bin"
                    if disk_name in used_names:
                        disk_name = f"{e['index']:02d}_{disk_name}"
                    used_names.add(disk_name)
                    payload = data[QSPI_BASE_OFFSET + e["offset"] : QSPI_BASE_OFFSET + e["offset"] + e["size"]]
                    (sub_dir / disk_name).write_bytes(payload)
                    entry_specs.append({
                        "index": e["index"],
                        "name": e["name"],
                        "raw_name_hex": e["raw_name_hex"],
                        "disk_name": disk_name,
                        "offset": e["offset"],
                        "pad": e["pad"],
                    })
                part_meta["qspi_dir"] = sub_name
                part_meta["qspi_entries"] = entry_specs

            manifest["partitions"].append(part_meta)

    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Unpacked {len(manifest['partitions'])} partitions into {out_dir}")
    return 0


def cmd_repack(args: argparse.Namespace) -> int:
    in_dir = Path(args.input)
    out_file = Path(args.output)
    manifest = json.loads((in_dir / "manifest.json").read_text(encoding="utf-8"))

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for p in manifest["partitions"]:
            if p["is_qspi"] and not args.raw_partitions:
                part_bytes = build_qspi_partition(
                    entries_spec=p["qspi_entries"],
                    files_dir=in_dir / "qspi" / p["qspi_dir"],
                    total_size=p["size"],
                    ascii_tag=p["footer_tag"],
                )
            else:
                part_bytes = (in_dir / "partitions" / p["disk_name"]).read_bytes()
                if args.fix_crc:
                    # Recompute outer CRC-32 if raw partition was patched
                    b = bytearray(part_bytes)
                    crc = crc32_ieee(bytes(b[:-FOOTER_TOTAL_LEN]))
                    struct.pack_into("<I", b, len(b) - FOOTER_TOTAL_LEN, crc)
                    part_bytes = bytes(b)

            ti = tarfile.TarInfo(name=p["tar_name"])
            ti.size = len(part_bytes)
            ti.mode = p["mode"]
            ti.uid = p["uid"]
            ti.gid = p["gid"]
            ti.uname = p["uname"]
            ti.gname = p["gname"]
            ti.mtime = p["mtime"]
            tf.addfile(ti, io.BytesIO(part_bytes))

    out_bytes = tar_buf.getvalue()
    # Pad to 10KB TAR record boundary (or exact original size if larger and matching)
    rem = len(out_bytes) % TAR_BLOCK_SIZE
    if rem:
        out_bytes += b"\x00" * (TAR_BLOCK_SIZE - rem)
    if args.exact_size and len(out_bytes) < manifest["tar_total_size"]:
        out_bytes += b"\x00" * (manifest["tar_total_size"] - len(out_bytes))

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(out_bytes)
    sha = hashlib.sha256(out_bytes).hexdigest()
    print(f"Repacked {out_file} ({len(out_bytes)} bytes, SHA-256={sha})")
    if sha == manifest.get("source_sha256"):
        print("EXACT BIT-FOR-BIT MATCH with original source SHA-256!")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Roland MV-1 (DD003) Firmware Unpacker/Repacker")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect and verify firmware checksums")
    p_ins.add_argument("input", help="Path to MV1_UPA_up.bin or mv1_sys_*.zip")
    p_ins.set_defaults(func=cmd_inspect)

    p_unp = sub.add_parser("unpack", help="Unpack TAR container and QSPI partitions")
    p_unp.add_argument("input", help="Path to MV1_UPA_up.bin or mv1_sys_*.zip")
    p_unp.add_argument("output", help="Output directory")
    p_unp.set_defaults(func=cmd_unpack)

    p_rep = sub.add_parser("repack", help="Repack unpacked directory into MV1_UPA_up.bin")
    p_rep.add_argument("input", help="Unpacked directory containing manifest.json")
    p_rep.add_argument("output", help="Output MV1_UPA_up.bin path")
    p_rep.add_argument("--raw-partitions", action="store_true", help="Use partitions/* files instead of rebuilding QSPI")
    p_rep.add_argument("--fix-crc", action="store_true", help="Recompute outer CRC-32 when using --raw-partitions")
    p_rep.add_argument("--exact-size", action="store_true", default=True, help="Pad TAR to original record size")
    p_rep.set_defaults(func=cmd_repack)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
