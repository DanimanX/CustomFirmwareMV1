#!/usr/bin/env python3
"""
Roland Verselab MV-1 (DD003) CORE1 (ARM Cortex-M / ZEN-Core BMC) Static Analyzer.

Analyzes plaintext idm1.bin (0x01100000) and sdram1.bin (0x61800000) extracted from DD003_C1A_up.bin:
  - Parses Cortex-M vector table & non-default IRQ handlers
  - Parses armlink scatter-load table to reconstruct exact RAM/MMIO/SDRAM memory map
  - Recovers all 577+ C++ RTTI classes, typeinfo structs, vtables, and virtual method entry points
  - Extracts the 3,220+ named ZEN-Core / MFX / Vocal / Looper / System parameter tables
  - Provides a lightweight ARMv7-M Thumb-16/Thumb-2 literal-pool & BL call target scanner
"""

import argparse
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


IDM_BASE = 0x01100000
SDRAM_BASE = 0x61800000

CORTEX_M_EXCEPTIONS = {
    0: "Initial_MSP",
    1: "Reset_Handler",
    2: "NMI_Handler",
    3: "HardFault_Handler",
    4: "MemManage_Handler",
    5: "BusFault_Handler",
    6: "UsageFault_Handler",
    11: "SVCall_Handler",
    12: "DebugMon_Handler",
    14: "PendSV_Handler",
    15: "SysTick_Handler",
}


class Core1Image:
    def __init__(self, idm_path: Path, sdram_path: Path):
        self.idm = idm_path.read_bytes()
        self.sdram = sdram_path.read_bytes()

    def read_mem(self, va: int, size: int) -> Optional[bytes]:
        if IDM_BASE <= va < IDM_BASE + len(self.idm):
            off = va - IDM_BASE
            return self.idm[off : off + size]
        if SDRAM_BASE <= va < SDRAM_BASE + len(self.sdram):
            off = va - SDRAM_BASE
            return self.sdram[off : off + size]
        return None

    def read_u32(self, va: int) -> Optional[int]:
        b = self.read_mem(va, 4)
        return struct.unpack("<I", b)[0] if b and len(b) == 4 else None

    def read_cstr(self, va: int, max_len: int = 128) -> Optional[str]:
        b = self.read_mem(va, max_len)
        if not b:
            return None
        z = b.find(b"\x00")
        if z <= 0:
            return None
        s = b[:z]
        if all(32 <= c < 127 for c in s):
            return s.decode("ascii")
        return None

    def is_code_va(self, va: int) -> bool:
        if not (va & 1):
            return False
        raw = va & ~1
        return (IDM_BASE <= raw < IDM_BASE + len(self.idm)) or (
            SDRAM_BASE <= raw < SDRAM_BASE + len(self.sdram)
        )

    def parse_vector_table(self, count: int = 80) -> List[Dict[str, Any]]:
        vecs = struct.unpack_from(f"<{count}I", self.idm, 0)
        default_irq = vecs[16]
        out = []
        for idx, addr in enumerate(vecs):
            if idx < 16:
                if addr != 0:
                    out.append({
                        "index": idx,
                        "name": CORTEX_M_EXCEPTIONS.get(idx, f"Exc_{idx}"),
                        "address": f"0x{addr:08x}",
                    })
            elif addr != 0 and addr != default_irq:
                out.append({
                    "index": idx,
                    "name": f"IRQ{idx - 16}",
                    "address": f"0x{addr:08x}",
                })
        return out

    def parse_scatter_table(self) -> List[Dict[str, Any]]:
        # Offset table at 0x34..0x3c in sdram1.bin points to armlink Region$$Table
        tbl_start = struct.unpack_from("<I", self.sdram, 0x34)[0]
        tbl_end = struct.unpack_from("<I", self.sdram, 0x38)[0]
        regions = []
        # Scan backwards from tbl_end in 16-byte entries for valid (src, dst, size, handler) tuples
        off = tbl_start
        while off + 16 <= tbl_end:
            src, dst, sz, handler = struct.unpack_from("<4I", self.sdram, off)
            if SDRAM_BASE <= handler < SDRAM_BASE + 0x200:
                regions.append({
                    "src": f"0x{src:08x}",
                    "dst": f"0x{dst:08x}",
                    "size": f"0x{sz:x}",
                    "size_bytes": sz,
                    "handler": f"0x{handler:08x}",
                })
                off += 16
            else:
                off += 4
        return regions

    def extract_rtti_classes(self) -> List[Dict[str, Any]]:
        classes = []
        seen = set()
        for m in re.finditer(rb"(?<=\x00)(\d{1,2})([A-Za-z_][A-Za-z0-9_]{2,60})(?=\x00)", self.sdram):
            n = int(m.group(1))
            name = m.group(2).decode("ascii")
            if len(name) != n or name in seen:
                continue
            seen.add(name)
            name_va = SDRAM_BASE + m.start(1)
            ti_off = self.sdram.find(struct.pack("<I", name_va))
            ti_va = (SDRAM_BASE + ti_off - 4) if ti_off != -1 else None
            vt_va = None
            methods: List[str] = []
            if ti_va is not None:
                vt_off = self.sdram.find(struct.pack("<I", ti_va))
                if vt_off != -1:
                    vt_va = SDRAM_BASE + vt_off
                    for i in range(1, 24):
                        w = self.read_u32(vt_va + i * 4)
                        if w is not None and self.is_code_va(w):
                            methods.append(f"0x{w:08x}")
                        elif i > 2:
                            break
            classes.append({
                "name": name,
                "name_va": f"0x{name_va:08x}",
                "typeinfo_va": f"0x{ti_va:08x}" if ti_va else None,
                "vtable_va": f"0x{vt_va:08x}" if vt_va else None,
                "methods": methods,
            })
        return sorted(classes, key=lambda c: c["name"])

    def extract_parameter_tables(self, min_len: int = 8) -> List[Dict[str, Any]]:
        words = struct.unpack("<" + "I" * (len(self.sdram) // 4), self.sdram[: len(self.sdram) & ~3])
        tables = []
        i = 0
        while i < len(words):
            if 0x61AB5000 <= words[i] <= 0x61AD0000 and self.read_cstr(words[i]):
                j = i
                names = []
                while j < len(words) and 0x61AB5000 <= words[j] <= 0x61AD0000:
                    s = self.read_cstr(words[j])
                    if not s:
                        break
                    names.append(s)
                    j += 1
                if len(names) >= min_len:
                    tables.append({
                        "va": f"0x{SDRAM_BASE + i * 4:08x}",
                        "count": len(names),
                        "parameters": names,
                    })
                    i = j
                    continue
            i += 1
        return tables

    def scan_function(self, start_va: int, length: int = 0x200) -> Dict[str, Any]:
        pc_base = start_va & ~1
        raw = self.read_mem(pc_base, length)
        if not raw:
            raise ValueError(f"Address 0x{start_va:08x} is outside IDM/SDRAM")
        literals = []
        calls = []
        i = 0
        while i + 2 <= len(raw):
            hw = struct.unpack_from("<H", raw, i)[0]
            pc = pc_base + i
            if (hw & 0xF800) == 0x4800:  # Thumb-16 LDR Rt, [PC, #imm8*4]
                rt = (hw >> 8) & 7
                pool_va = ((pc + 4) & ~3) + (hw & 0xFF) * 4
                val = self.read_u32(pool_va)
                if val is not None:
                    entry = {
                        "pc": f"0x{pc:08x}",
                        "reg": f"r{rt}",
                        "pool_va": f"0x{pool_va:08x}",
                        "value": f"0x{val:08x}",
                    }
                    cstr = self.read_cstr(val)
                    if cstr:
                        entry["string"] = cstr
                    literals.append(entry)
                i += 2
            elif (hw & 0xF800) in (0xE800, 0xF000, 0xF800) and i + 4 <= len(raw):
                hw2 = struct.unpack_from("<H", raw, i + 2)[0]
                if (hw & 0xF800) == 0xF000 and (hw2 & 0xD000) == 0xD000:
                    S = (hw >> 10) & 1
                    imm10 = hw & 0x3FF
                    J1 = (hw2 >> 13) & 1
                    J2 = (hw2 >> 11) & 1
                    imm11 = hw2 & 0x7FF
                    I1 = ~(J1 ^ S) & 1
                    I2 = ~(J2 ^ S) & 1
                    imm25 = (S << 24) | (I1 << 23) | (I2 << 22) | (imm10 << 12) | (imm11 << 1)
                    if S:
                        imm25 -= 1 << 25
                    target = (pc + 4 + imm25) & 0xFFFFFFFF
                    calls.append({"pc": f"0x{pc:08x}", "target": f"0x{target:08x}"})
                i += 4
            else:
                i += 2
        return {"start_va": f"0x{start_va:08x}", "literals": literals, "bl_calls": calls}


def load_image(c1a_dir: Path) -> Core1Image:
    return Core1Image(c1a_dir / "idm1.bin", c1a_dir / "sdram1.bin")


def main() -> int:
    parser = argparse.ArgumentParser(description="Roland MV-1 (DD003) CORE1 Static Analyzer")
    parser.add_argument("c1a_dir", help="Directory containing idm1.bin and sdram1.bin")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("overview", help="Show vector table, scatter memory map, RTTI and parameter counts")

    p_rtti = sub.add_parser("rtti", help="List C++ RTTI classes (optionally filtered)")
    p_rtti.add_argument("--filter", default="", help="Substring filter")
    p_rtti.add_argument("--json", action="store_true", help="Output JSON")

    p_prm = sub.add_parser("params", help="Dump extracted ZEN-Core/MFX parameter name tables")
    p_prm.add_argument("-o", "--output", help="Output JSON path")

    p_fn = sub.add_parser("func", help="Scan a Thumb function for literal pool values and BL targets")
    p_fn.add_argument("va", help="Hex virtual address (e.g. 0x61885d19)")
    p_fn.add_argument("--len", type=lambda x: int(x, 0), default=0x200, help="Bytes to scan")

    args = parser.parse_args()
    img = load_image(Path(args.c1a_dir))

    if args.cmd == "overview":
        vecs = img.parse_vector_table()
        regions = img.parse_scatter_table()
        rtti = img.extract_rtti_classes()
        prms = img.extract_parameter_tables()
        print(f"IDM   : 0x{IDM_BASE:08x} ({len(img.idm)} bytes)")
        print(f"SDRAM : 0x{SDRAM_BASE:08x} ({len(img.sdram)} bytes)")
        print(f"\nActive Vector Table Entries ({len(vecs)}):")
        for v in vecs:
            print(f"  [{v['index']:2d}] {v['name']:<18} {v['address']}")
        print(f"\nScatter-Load Regions ({len(regions)}):")
        for r in regions:
            print(f"  src={r['src']} -> dst={r['dst']} size={r['size']:<8} handler={r['handler']}")
        print(f"\nRecovered C++ RTTI classes: {len(rtti)}")
        print(f"Recovered parameter tables: {len(prms)} (total {sum(t['count'] for t in prms)} entries)")
        for t in prms:
            print(f"  {t['va']}: {t['count']:4d} params (e.g. {t['parameters'][:3]})")
        return 0

    if args.cmd == "rtti":
        classes = img.extract_rtti_classes()
        if args.filter:
            f = args.filter.lower()
            classes = [c for c in classes if f in c["name"].lower()]
        if args.json:
            print(json.dumps(classes, indent=2))
        else:
            for c in classes:
                print(f"{c['name']:<32} vt={str(c['vtable_va']):<12} methods={len(c['methods'])}")
        return 0

    if args.cmd == "params":
        prms = img.extract_parameter_tables()
        text = json.dumps(prms, indent=2) + "\n"
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
            print(f"Wrote {sum(t['count'] for t in prms)} parameter names to {args.output}")
        else:
            print(text)
        return 0

    if args.cmd == "func":
        res = img.scan_function(int(args.va, 0), args.len)
        print(json.dumps(res, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
