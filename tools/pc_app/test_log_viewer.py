import tempfile
import time
import unittest
from pathlib import Path

from pc_app import protocol as p
from pc_app.log_viewer import load_log
from pc_app.sources import SimulatorSource


def make_log(path, seconds=1.0, drop=0.0):
    src = SimulatorSource(drop_prob=drop, seed=7)
    parser_input = bytearray()
    src.write(p.build_command(p.CMD_SET_STREAMS, 0x07))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        parser_input.extend(src.read())
        time.sleep(0.005)
    Path(path).write_bytes(bytes(parser_input))


class LogViewerTest(unittest.TestCase):
    def test_load_complete_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "LOG001.BIN"
            make_log(f, 1.0)
            model, stats = load_log(f)
        self.assertGreater(stats.per_stream["imu"], 80)
        self.assertGreater(stats.per_stream["temp"], 0)
        self.assertEqual(stats.lost, 0)
        self.assertEqual(stats.crc_errors, 0)
        self.assertAlmostEqual(stats.duration_s, 1.0, delta=0.3)

    def test_truncated_and_lossy_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "LOG002.BIN"
            make_log(f, 0.8, drop=0.1)
            data = f.read_bytes()
            f.write_bytes(data[:-5])           # avkuttet siste pakke (kort trukket ut midt i skriving)
            model, stats = load_log(f)
        self.assertGreater(stats.lost, 0)
        self.assertGreater(stats.packets, 50)


if __name__ == "__main__":
    unittest.main()
