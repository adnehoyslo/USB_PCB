"""Tester Python-protokollen og at den gir byte-identiske pakker med C++-versjonen.

Kjør fra tools/:  python3 -I -m unittest pc_app.test_protocol   (eller uten -I)
Kryss-sjekken mot C++ kjører hvis g++ finnes.
"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from pc_app import protocol as p

ROOT = Path(__file__).resolve().parents[2]


class ProtocolTest(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(p.crc8(b"123456789"), 0xF4)

    def test_roundtrip_and_chunking(self):
        pkts = [p.build_packet(p.TYPE_IMU, i, 1000 + i, p.encode_imu((i, -i, 3, 4, 5, 6))) for i in range(5)]
        stream = b"".join(pkts)
        parser = p.PacketParser()
        out = []
        for i in range(0, len(stream), 7):  # bevisst ujevne biter
            out.extend(parser.feed(stream[i:i + 7]))
        self.assertEqual([x.seq for x in out], list(range(5)))
        self.assertEqual(parser.crc_errors, 0)

    def test_resync_after_corruption(self):
        good1 = p.build_packet(p.TYPE_VBUS, 1, 10, p.encode_power(100, -5, 7))
        bad = bytearray(p.build_packet(p.TYPE_VBUS, 2, 20, p.encode_power(100, 5, 7)))
        bad[8] ^= 0xFF
        good3 = p.build_packet(p.TYPE_VBUS, 3, 30, p.encode_power(100, 5, 7))
        parser = p.PacketParser()
        out = list(parser.feed(b"\x00\xAA" + good1 + bytes(bad) + good3))
        self.assertEqual([x.seq for x in out], [1, 3])
        self.assertGreaterEqual(parser.crc_errors, 1)

    def test_temperature_decode(self):
        self.assertAlmostEqual(p.decode_temp(p.encode_temp(25.5))[0], 25.5, places=2)
        import math
        self.assertTrue(math.isnan(p.decode_temp(b"\x00\x80")[0]))   # -32768 = ugyldig

    def test_decode_scaling(self):
        ax, ay, az, gx, gy, gz = p.decode_imu(p.encode_imu((4096, 0, -4096, 164, 0, 0)))
        self.assertAlmostEqual(ax, 1.0)
        self.assertAlmostEqual(az, -1.0)
        self.assertAlmostEqual(gx, 10.0)
        v, i, pw = p.decode_power(p.TYPE_TRIMMER, p.encode_power(3125, 256, 8))
        self.assertAlmostEqual(v, 5.0)
        self.assertAlmostEqual(i, 1.0)
        self.assertAlmostEqual(pw, 8 * 0.125)

    @unittest.skipUnless(shutil.which("g++"), "g++ mangler")
    def test_matches_cpp(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "ptest"
            subprocess.run(["g++", "-std=c++17", f"-I{ROOT / 'App/Protocol'}",
                            str(ROOT / "tools/host_test/protocol_test.cpp"),
                            str(ROOT / "App/Protocol/Packet.cpp"),
                            str(ROOT / "App/Protocol/Streamer.cpp"), "-o", str(exe)], check=True)
            lines = subprocess.run([str(exe), "golden"], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(bytes.fromhex(lines[0]), p.build_packet(p.TYPE_IMU, 7, 123456, bytes.fromhex("010002000300ffff008 0ff7f".replace(" ", ""))))
        self.assertEqual(bytes.fromhex(lines[1]), p.build_packet(p.TYPE_VBUS, 255, 0xDEADBEEF, bytes.fromhex("341 2feff7856".replace(" ", ""))))
        self.assertEqual(bytes.fromhex(lines[2]), p.build_command(p.CMD_SET_STREAMS, 0x0F))


if __name__ == "__main__":
    unittest.main()
