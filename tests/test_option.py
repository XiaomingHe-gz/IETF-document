import csv
import tempfile
import unittest
from pathlib import Path

from sim.collector import Collector
from sim.csv_export import export_all
from sim.export import (
    BatchCountRecord, BatchFirstTsRecord, TimestampRecord, TraceDataRecord,
    pack_record, unpack_record,
)
from sim.ipv6 import build_ipv6_packet, parse_ipv6_packet
from sim.option import ExtendedDexOption


class TestExtendedDexOption(unittest.TestCase):

    def test_roundtrip_full(self):
        opt = ExtendedDexOption(namespace_id=0x1234, flags=0xAA, trace_type=0x010203,
                                d=True, l=True, flow_id=0xDEADBEEF, sn=42, mpn=7)
        data = opt.encode()
        self.assertEqual(len(data), 8 + 12)
        dec = ExtendedDexOption.decode(data)
        self.assertEqual(dec, opt)

    def test_minimal_option(self):
        opt = ExtendedDexOption(namespace_id=0x0001, trace_type=0x800000, flow_id=9, sn=0)
        self.assertEqual(len(opt.encode()), 16)  # 8 + 2*4

    def test_optional_field_order_and_unknown_flag(self):
        # draft §5：可选字段按 bit 自最高有效位起排列；未知标志位必须忽略对应字段
        opt = ExtendedDexOption(namespace_id=1, trace_type=0, l=True,
                                flow_id=1, sn=2, mpn=3,
                                unknown_fields={0x20: b"\x01\x02\x03\x04"})
        data = opt.encode()
        dec = ExtendedDexOption.decode(data)
        self.assertEqual((dec.flow_id, dec.sn, dec.mpn), (1, 2, 3))
        self.assertEqual(dec.unknown_fields, {0x20: b"\x01\x02\x03\x04"})
        # 位序：Flow ID(bit0) → SN(bit1) → 未知(bit2) → MPN(bit4)
        self.assertEqual(data[8:12], (1).to_bytes(4, "big"))
        self.assertEqual(data[12:16], (2).to_bytes(4, "big"))
        self.assertEqual(data[16:20], b"\x01\x02\x03\x04")
        self.assertEqual(data[20:24], (3).to_bytes(4, "big"))

    def test_reserved_bits_ignored_on_decode(self):
        # draft §5：保留位发送置 0、接收忽略
        body = bytearray(ExtendedDexOption(namespace_id=1, trace_type=0, l=True).encode())
        body[7] |= 0x3F
        dec = ExtendedDexOption.decode(bytes(body))
        self.assertFalse(dec.d)
        self.assertTrue(dec.l)

    def test_truncated(self):
        with self.assertRaises(ValueError):
            ExtendedDexOption.decode(b"\x00" * 7)
        # 标志位置位但可选字段缺失
        body = bytearray(b"\x00" * 8)
        body[3] = 0x80  # Extension-Flags: Flow ID 置位
        with self.assertRaises(ValueError):
            ExtendedDexOption.decode(bytes(body) + b"\x00" * 2)

    def test_dl_bits(self):
        opt = ExtendedDexOption(namespace_id=1, trace_type=0, d=True, l=False)
        body = opt.encode()
        self.assertEqual(body[7], 0x80)
        opt2 = ExtendedDexOption(namespace_id=1, trace_type=0, d=False, l=True)
        self.assertEqual(opt2.encode()[7], 0x40)


class TestIpv6Encapsulation(unittest.TestCase):

    def test_hbh_roundtrip(self):
        payload = b"\x00" * 64
        opt = ExtendedDexOption(namespace_id=0x0001, trace_type=0, l=True,
                                flow_id=0x12345678, sn=5, mpn=3)
        pkt = build_ipv6_packet("2001:db8:1::1", "2001:db8:2::1", payload, opt, in_hbh=True)
        # HbH 头长度必须为 8 的倍数
        hbh_len = (pkt[41] + 1) * 8
        self.assertEqual(hbh_len % 8, 0)
        info, parsed_payload, dex = parse_ipv6_packet(pkt)
        self.assertEqual(parsed_payload, payload)
        self.assertEqual(dex, opt)
        self.assertEqual(info["src"], "2001:db8:1::1")

    def test_doh_roundtrip(self):
        opt = ExtendedDexOption(namespace_id=2, trace_type=0, flow_id=7, sn=1)
        pkt = build_ipv6_packet("2001:db8:1::1", "2001:db8:2::1", b"x" * 32, opt, in_hbh=False)
        _, payload, dex = parse_ipv6_packet(pkt)
        self.assertEqual(payload, b"x" * 32)
        self.assertEqual(dex, opt)


class TestExportRecords(unittest.TestCase):

    def test_pack_unpack_roundtrip(self):
        records = [
            BatchCountRecord(2, 0x12345678, 3, 1, 98),
            TimestampRecord(2, 0x12345678, 3, 42, 532.96),
            BatchFirstTsRecord(3, 0x12345678, 2, 0, 783.86),
            TraceDataRecord(2, 0x12345678, 26, 532.96, 101, 102, 8, 30.0),
        ]
        for rec in records:
            dec = unpack_record(pack_record(rec))
            self.assertEqual(dec, rec)


class TestCsvExport(unittest.TestCase):

    def _collector(self):
        col = Collector()
        col.add(BatchCountRecord(1, 0xF00, 0, 0, 100))
        col.add(BatchCountRecord(2, 0xF00, 0, 0, 98))
        col.add(TimestampRecord(1, 0xF00, 0, 5, 0.0))
        col.add(TimestampRecord(2, 0xF00, 0, 5, 500.0))
        col.add(TraceDataRecord(1, 0xF00, 5, 0.0, ingress_if=1, egress_if=2))
        return col

    def test_export_all(self):
        with tempfile.TemporaryDirectory() as td:
            files = export_all(self._collector(), td, exporter_order=[1, 2], node_order=[1, 2])
            self.assertEqual(len(files), 6)
            with open(Path(td) / "loss.csv", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0][0], "flow_id")
            self.assertEqual(rows[1][:5], ["3840", "0", "0", "100", "98"])
            self.assertEqual(rows[1][5:], ["2", "2"])
            with open(Path(td) / "delay_per_packet.csv", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[1][:6], ["3840", "0", "5", "0.000", "500.000", "500.000"])


if __name__ == "__main__":
    unittest.main()
