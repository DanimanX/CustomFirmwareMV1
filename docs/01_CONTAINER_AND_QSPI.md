# 01 — Container Format, Checksums & QSPI Filesystem

This document specifies the exact binary container formats used by the Roland Verselab MV-1 (`DD003`) system program update (`mv1_sys_v182.zip` → `MV1_UPA_up.bin`).

---

## 1. Packaging Hierarchy

```mermaid
flowchart TD
    ZIP["mv1_sys_v182.zip\n(Distribution Archive)"] --> TAR["MV1_UPA_up.bin\nGNU TAR (10 KB blocking, 20,592,640 B)"]

    TAR --> C0A["DD003_C0A_up.bin (3.81 MB)\nApp1_Main 0x60 Header + 64-bit ECB Payload"]
    TAR --> C0C["DD003_C0C_up.bin (8.00 MB)\nQSPI FS — 18 Preset Bank Files"]
    TAR --> C1A["DD003_C1A_up.bin (4.00 MB)\nQSPI FS — idm1.bin + sdram1.bin"]
    TAR --> C1C["DD003_C1C_up.bin (4.00 MB)\nQSPI FS — 16 Wave/Sample/Metro Files"]

    C0A --> TRL["52-Byte Partition Trailer\nIEEE CRC-32 (4 B) + ASCII Version/Commit (48 B)"]
    C0C --> QSPI_CHK["Internal QSPI Entry Checksum\nsum(uint16 LE) mod 0x10000 (4 KB aligned)"]
    C1A --> QSPI_CHK
    C1C --> QSPI_CHK
    QSPI_CHK --> TRL
```

---

## 2. Outer Distribution Container (`MV1_UPA_up.bin`)

- **Format**: Uncompressed **GNU TAR** (`ustar  \0` magic at byte 257), 10,240-byte blocking factor.
- **Total size (v1.82)**: `20,592,640` bytes (`2011 × 10240`).
- **SHA-256 (v1.82 `MV1_UPA_up.bin`)**: `4f429370994aaee50e4b07d829337b5e405e048b50e25f8bd08c16fa78c433fa`.

### Archive Members
All entries are stored with mode `0o777`, uid `1000`, gid `1000`, empty `uname`/`gname`:

| TAR Path | Size (bytes) | Hex Size | Description |
|---|---:|---|---|
| `./_tmp/DD003_C0A_up.bin` | 3,810,704 | `0x3a2590` | CORE0 Application (`App1_Main`) |
| `./_tmp/DD003_C0C_up.bin` | 8,388,576 | `0x7fffe0` | CORE0 Preset Content (8 MB QSPI partition) |
| `./_tmp/DD003_C1A_up.bin` | 4,194,144 | `0x3fff60` | CORE1 Application (`idm1.bin` + `sdram1.bin`, 4 MB QSPI) |
| `./_tmp/DD003_C1C_up.bin` | 4,194,144 | `0x3fff60` | CORE1 Wave/Sample Metadata Content (4 MB QSPI) |

---

## 3. Partition Footer & Outer CRC-32

Every `DD003_*_up.bin` image ends with a **52-byte trailer**:

| Offset | Size | Type | Description |
|---|---:|---|---|
| `len - 52` | 4 | `uint32` | Little-endian IEEE 802.3 CRC-32 over bytes `[0 .. len - 52)` |
| `len - 48` | 16 | `ASCII` | Partition ID (e.g. `"Roland DD003_C1A"`) |
| `len - 32` | 8 | `ASCII` | Version tag (e.g. `"VER.1.82"`) |
| `len - 24` | 8 | `ASCII` | Build tag (e.g. `"BLD.0088"`) |
| `len - 16` | 16 | `ASCII` | Commit tag (e.g. `"Commit:9b80e-mod"`) |

### Verified v1.82 CRC-32 Values
- `DD003_C0A_up.bin`: `0x261c9948`
- `DD003_C0C_up.bin`: `0x68a1cc8d`
- `DD003_C1A_up.bin`: `0x801a904d`
- `DD003_C1C_up.bin`: `0xa99a68b2`

---

## 4. `QSPI` Filesystem Partition Layout (`C0C`, `C1A`, `C1C`)

All gaps between directory, file payloads, and the 52-byte footer are zero-filled (`0x00`).

### Partition Header (`0x00..0x2f`)
```c
struct qspi_partition_header {
    uint32_t payload_total_size;   // 0x00: len(file) - 0x30 (offset of 48B ASCII footer)
    uint8_t  reserved[28];         // 0x04: all 0x00
    char     magic[4];             // 0x20: "QSPI" (0x51 0x53 0x50 0x49)
    uint32_t dir_header_offset;    // 0x24: 0x00000020
    uint32_t entry_size;           // 0x28: 0x00000020 (32 bytes per entry)
    uint32_t entry_count;          // 0x2c: number of files (C0C=18, C1A=2, C1C=16)
};
```

### Directory Entry (`0x30 + index * 0x20`, 32 bytes each)
```c
struct qspi_dir_entry {
    char     name[16];     // +0x00: Null-padded ASCII name (truncated to 16 chars if >=16)
    uint32_t offset;       // +0x10: Offset RELATIVE to 0x20 (4 KB / 0x1000 aligned)
    uint32_t size;         // +0x14: Exact payload byte length
    uint32_t checksum16;   // +0x18: 16-bit LE word sum (see below)
    uint32_t reserved;     // +0x1c: 0x00000000
};
```

### Internal QSPI Entry Checksum Algorithm (Verified 36/36 Entries)
```python
def qspi_checksum16(data: bytes) -> int:
    if len(data) & 1:
        data = data + b"\x00"  # odd trailing byte zero-padded as uint16 LE
    words = struct.unpack("<" + "H" * (len(data) // 2), data)
    return sum(words) & 0xFFFF
```

Example: `qspi_ver_def.h` (123 bytes) → `qspi_checksum16` = `0x5235` (exact match in both `C0C` and `C1C`).

---

## 5. `DD003_C0A_up.bin` (`App1_Main`) Header & Encryption Properties

`DD003_C0A_up.bin` does **not** use the `QSPI` wrapper. Instead it starts with a 96-byte (`0x60`) cleartext bootloader header followed by an encrypted payload:

| Offset | Size | Value (v1.82) | Meaning |
|---|---:|---|---|
| `0x00` | 16 | `"App1_Main\0..."` | Application image tag |
| `0x10` | 16 | `"----/--/-- --:--"` | Timestamp placeholder |
| `0x20` | 8 | `"0.010001"` | Header format version |
| `0x28` | 4 | `0x60000000` | SDRAM load / execution base address |
| `0x2c` | 4 | `0x00000000` | Reserved |
| `0x30` | 4 | `0x000c0040` | QSPI flash offset of descriptor (768 KB + `0x40`) |
| `0x34` | 12 | `0xffffffff * 3` | Unused flash region markers |
| `0x40` | 4 | `0x000c0060` | QSPI flash offset of payload (768 KB + `0x60`) |
| `0x44` | 4 | `0x003a24f0` | Payload byte length (3,810,544 bytes) |
| `0x48` | 4 | `0x60000000` | Target SDRAM address |
| `0x4c` | 4 | `0x00000000` | Reserved |
| `0x50` | 4 | `0xbda15c9b` | Header tag / inner checksum |
| `0x54` | 4 | `0xb6020001` | Image flags / build metadata |
| `0x58` | 8 | `0x00000000`, `0xffffffff` | Reserved |
| `0x60` | 3,810,544 | Encrypted bytes | CORE0 binary payload |

### Statistical Evidence of 64-bit ECB Block Encryption
- Total 8-byte blocks in payload: `476,318`; unique blocks: `320,741`.
- The 8-byte block `6b4c9a852c732831` occurs **36,987 times** (including continuously across trailing zero-padding), demonstrating a **64-bit block cipher in ECB mode**.
- The decryption key and bootloader live in CORE0 flash `0x00000000`–`0x000bffff` (768 KB) and are **not** included in the update `.zip`.

---

## 6. Bit-Exact Round-Trip Verification

Using `tools/mv1_fw_tool.py`:
- Unpacking `mv1_sys_v182.zip` → repacking all QSPI partitions (`C0C`, `C1A`, `C1C`) and the GNU TAR container reproduces the exact SHA-256 `4f429370994aaee50e4b07d829337b5e405e048b50e25f8bd08c16fa78c433fa`.
