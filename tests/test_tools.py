#!/usr/bin/env python3
"""Automated unit & integration tests for Roland MV-1 (DD003) firmware tools."""

import hashlib
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import mv1_fw_tool as fw
import mv1_preset_parser as pp
import mv1_core1_analyzer as c1
import mv1_sysex_ctrl as sx
import mv1_core1_patcher as cp
import mv1_patch_editor as pe


class TestFirmwareTool(unittest.TestCase):
    def test_qspi_checksum16_even_and_odd(self):
        # Even length: 0x0201 + 0x0403 = 0x0604
        self.assertEqual(fw.qspi_checksum16(b"\x01\x02\x03\x04"), 0x0604)
        # Odd length: 0x0201 + 0x0003 = 0x0204
        self.assertEqual(fw.qspi_checksum16(b"\x01\x02\x03"), 0x0204)

    def test_qspi_build_and_parse_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "hello.txt").write_bytes(b"Hello MV-1!")  # odd length (11 B)
            (td / "data.bin").write_bytes(bytes(range(64)))
            entries_spec = [
                {"name": "hello.txt", "disk_name": "hello.txt"},
                {"name": "data.bin", "disk_name": "data.bin"},
            ]
            tag = "Roland DD003_TSTVER.0.01BLD.0001Commit:000000000"
            self.assertEqual(len(tag), 48)
            img = fw.build_qspi_partition(entries_spec, td, 0x10000, tag)
            stored_crc, calc_crc, parsed_tag = fw.parse_partition_footer(img)
            self.assertEqual(stored_crc, calc_crc)
            self.assertEqual(parsed_tag, tag)
            parsed = fw.parse_qspi_entries(img)
            self.assertEqual(len(parsed), 2)
            self.assertTrue(all(e["chk_ok"] for e in parsed))
            self.assertEqual(parsed[0]["name"], "hello.txt")
            self.assertEqual(parsed[0]["size"], 11)
            self.assertEqual(parsed[1]["offset"], 0x2000)


class TestMusePresetParser(unittest.TestCase):
    def _wrap_table(self, t, sub, ver, rsz, records, bank=0):
        payload_size = 12 + len(records) * rsz
        hdr = struct.pack("<HHIIIHHII", t, sub, 0x10, payload_size, ver, len(records), bank, 0x0C, rsz)
        return hdr + b"".join(records)

    def test_parse_tone_kit_spf_wpf(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # Synthetic PCM-EX Tone (1632 bytes)
            rec = bytearray(0x660)
            rec[0:16] = b"Test SuperSAW   "
            rec[0x10] = 42
            rec[0x14] = 100
            struct.pack_into("<HHH", rec, 0x0C8 + 0x18, 2, 123, 124)
            tone_path = td / "tone.bin"
            tone_path.write_bytes(self._wrap_table(4, 0x17, 39, 0x660, [bytes(rec)]))

            tables = pp.parse_muse_file(tone_path)
            self.assertEqual(len(tables), 1)
            self.assertEqual(tables[0]["type"], "TONE")
            t0 = tables[0]["records"][0]
            self.assertEqual(t0["name"], "Test SuperSAW")
            self.assertEqual(t0["format"], "PCM-EX")
            self.assertEqual(t0["partials"][0]["wave_num_l"], 123)

            # Synthetic WPF (36 bytes)
            wpf_rec = struct.pack(
                "<HHIIIBBHIhHII",
                0x0800, 0x0800, 0x80001000, 0x80002000, 0x80003000,
                1, 60, 0x8000, 0x10000000, -10, 0, 0, 0x00210278,
            )
            self.assertEqual(len(wpf_rec), 36)
            wpf_path = td / "wpf.bin"
            wpf_path.write_bytes(self._wrap_table(1, 0x11, 0, 36, [wpf_rec]))
            wt = pp.parse_muse_file(wpf_path)[0]["records"][0]
            self.assertEqual(wt["wrom_chip"], 1)
            self.assertEqual(wt["root_key"], 60)


class TestCore1Analyzer(unittest.TestCase):
    def test_synthetic_vector_and_ldr_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            idm = bytearray(0x200)
            # MSP, Reset_Handler, Default IRQ
            struct.pack_into("<II", idm, 0, 0x200A81D8, 0x01100101)
            for i in range(16, 40):
                struct.pack_into("<I", idm, i * 4, 0x01100141)
            struct.pack_into("<I", idm, 22 * 4, 0x01100121)  # IRQ6
            # At 0x100: Thumb-16 LDR r0, [PC, #0] -> 0x4800, NOP -> 0xbf00, pool @ 0x104 = 0x4003c000
            struct.pack_into("<HHI", idm, 0x100, 0x4800, 0xBF00, 0x4003C000)
            (td / "idm1.bin").write_bytes(bytes(idm))
            (td / "sdram1.bin").write_bytes(bytes(0x200))

            img = c1.load_image(td)
            vecs = img.parse_vector_table(count=40)
            names = [v["name"] for v in vecs]
            self.assertIn("Reset_Handler", names)
            self.assertIn("IRQ6", names)

            scan = img.scan_function(0x01100101, 0x10)
            self.assertEqual(scan["literals"][0]["value"], "0x4003c000")


@unittest.skipUnless((ROOT / "mv1_sys_v182.zip").exists(), "Local mv1_sys_v182.zip not present")
class TestLocalFirmwareIntegration(unittest.TestCase):
    def test_bit_exact_roundtrip_and_parsers(self):
        zip_path = ROOT / "mv1_sys_v182.zip"
        orig_tar = fw.load_tar_bytes(zip_path)
        orig_sha = hashlib.sha256(orig_tar).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            unp = Path(tmp) / "unp"
            rep = Path(tmp) / "rep.bin"

            class Args:
                pass

            a_unp = Args()
            a_unp.input = str(zip_path)
            a_unp.output = str(unp)
            self.assertEqual(fw.cmd_unpack(a_unp), 0)

            a_rep = Args()
            a_rep.input = str(unp)
            a_rep.output = str(rep)
            a_rep.raw_partitions = False
            a_rep.fix_crc = False
            a_rep.exact_size = True
            self.assertEqual(fw.cmd_repack(a_rep), 0)

            rep_sha = hashlib.sha256(rep.read_bytes()).hexdigest()
            self.assertEqual(orig_sha, rep_sha)

            # Verify CORE1 analyzer on unpacked C1A
            img = c1.load_image(unp / "qspi" / "DD003_C1A")
            self.assertGreaterEqual(len(img.extract_rtti_classes()), 570)
            prms = img.extract_parameter_tables()
            self.assertGreaterEqual(sum(t["count"] for t in prms), 3200)

            # Verify MUSE parser on DD003_C0C
            c0c_tones = pp.parse_muse_file(unp / "qspi" / "DD003_C0C" / "tn_pcmEx_dd003_0")
            self.assertEqual(c0c_tones[0]["count"], 60)

            # Verify 100% lossless PCM-EX tone round-trip on tone_pcmEx_snsyn
            snsyn_path = unp / "qspi" / "DD003_C0C" / "tone_pcmEx_snsyn"
            snsyn_raw = snsyn_path.read_bytes()
            for idx in (0, 1, 14, 100, 1108):
                orig = snsyn_raw[0x1C + idx * 0x660 : 0x1C + (idx + 1) * 0x660]
                self.assertEqual(pe.encode_tone(pe.decode_tone(orig, is_pcmex=True)), orig)


class TestSysExAndPatcher(unittest.TestCase):
    def test_roland_sysex_dt1_checksum_and_decode(self):
        msg = sx.build_sysex_dt1(bytes([0x18, 0x00, 0x20, 0x00]), bytes([0x03, 0x00]))
        dec = sx.parse_sysex(msg)
        self.assertTrue(dec["checksum_ok"])
        self.assertEqual(dec["command"], "DT1")
        self.assertEqual(dec["address"], "18 00 20 00")
        self.assertEqual(dec["payload"], "03 00")

    def test_thumb2_branch_roundtrip_and_dry_run_patcher(self):
        for link, expected_mnem in [(True, "BL"), (False, "B.W")]:
            enc = cp.encode_thumb2_branch(0x61885D18, 0x61B78400, link=link)
            mnem, target = cp.decode_thumb2_branch(0x61885D18, enc)
            self.assertEqual(mnem, expected_mnem)
            self.assertEqual(target, 0x61B78400)

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "idm1.bin").write_bytes(b"\x00" * 0x100)
            sd = bytearray(b"\x00" * 0x200)
            sd[0x10:0x14] = b"\x00\xbf\x00\xbf"  # NOP; NOP
            (td / "sdram1.bin").write_bytes(bytes(sd))
            spec = {
                "code_caves": [{"name": "test_cave", "va": "0x61800200", "bytes": "70 47 00 bf"}],
                "patches": [{
                    "name": "hook_test",
                    "va": "0x61800010",
                    "expected_bytes": "00 bf 00 bf",
                    "branch_to": "0x61800200",
                    "link": True,
                }],
            }
            rep = cp.apply_patch_spec(td, spec, dry_run=True)
            self.assertEqual(len(rep["applied_caves"]), 1)
            self.assertEqual(len(rep["applied_hooks"]), 1)
            # Dry run must not modify sdram1.bin
            self.assertEqual((td / "sdram1.bin").stat().st_size, 0x200)

    def test_synthetic_pcmex_editor_roundtrip(self):
        raw = bytearray(0x660)
        raw[0:16] = b"Unit SuperSAW   "
        raw[0x598] = 1
        raw[0x599] = 4
        raw[0x5D0] = 3  # SuperSAW
        raw[0x5D1] = 5  # JUNO
        raw[0x5D6] = 24  # SuperSAW Detune
        raw[0x5DA] = 1  # VCF
        raw[0x5DB] = 2  # -24dB
        dec = pe.decode_tone(bytes(raw), is_pcmex=True)
        self.assertEqual(dec["partials"][0]["pcmex"]["osc_type"], "SuperSAW")
        self.assertEqual(dec["partials"][0]["pcmex"]["va_waveform"], "JUNO")
        self.assertEqual(dec["partials"][0]["pcmex"]["filter_slope"], "-24dB")
        self.assertEqual(pe.encode_tone(dec), bytes(raw))


if __name__ == "__main__":
    unittest.main()
