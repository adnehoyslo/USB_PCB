"""Ende-til-ende uten GUI: simulator -> parser -> modell, inkludert tapsdeteksjon og kommandoer."""
import tempfile
import time
import unittest
from pathlib import Path

from pc_app import protocol as p
from pc_app.model import DataModel
from pc_app.sources import SimulatorSource


def run(src, model, parser, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for pkt in parser.feed(src.read()):
            model.handle(pkt)
        time.sleep(0.005)


class ModelTest(unittest.TestCase):
    def test_streams_only_when_enabled(self):
        src, model, parser = SimulatorSource(seed=1), DataModel(), p.PacketParser()
        run(src, model, parser, 0.2)
        self.assertEqual(sum(model.received.values()), 0)           # ingenting før kommando
        src.write(p.build_command(p.CMD_SET_STREAMS, p.STREAM_IMU))
        run(src, model, parser, 0.5)
        self.assertGreater(model.received[p.TYPE_IMU], 30)
        self.assertEqual(model.received[p.TYPE_VBUS], 0)
        self.assertEqual(model.mcu_status["active"], p.STREAM_IMU)  # MCU bekrefter

    def test_loss_detection(self):
        src, model, parser = SimulatorSource(drop_prob=0.1, seed=2), DataModel(), p.PacketParser()
        src.write(p.build_command(p.CMD_SET_STREAMS, p.STREAM_IMU | p.STREAM_VBUS))
        run(src, model, parser, 1.5)
        total = model.received[p.TYPE_IMU] + model.lost[p.TYPE_IMU]
        self.assertGreater(model.lost[p.TYPE_IMU], 0)
        self.assertAlmostEqual(model.lost[p.TYPE_IMU] / total, 0.1, delta=0.07)

    def test_corruption_counts_as_loss_not_garbage(self):
        src, model, parser = SimulatorSource(corrupt_prob=0.2, seed=3), DataModel(), p.PacketParser()
        src.write(p.build_command(p.CMD_SET_STREAMS, p.STREAM_TRIMMER))
        run(src, model, parser, 1.0)
        self.assertGreater(parser.crc_errors, 0)
        self.assertGreater(model.lost[p.TYPE_TRIMMER], 0)
        t, y = model.series["trimmer"].window(100)
        self.assertTrue(((y[0] > 2.5) & (y[0] < 4.0)).all())        # ingen korrupte verdier slapp gjennom

    def test_temperature_follows_imu_stream(self):
        src, model, parser = SimulatorSource(seed=5), DataModel(), p.PacketParser()
        src.write(p.build_command(p.CMD_SET_STREAMS, p.STREAM_VBUS))
        run(src, model, parser, 0.3)
        self.assertEqual(model.received[p.TYPE_IMU_TEMP], 0)        # ikke uten IMU
        src.write(p.build_command(p.CMD_SET_STREAMS, p.STREAM_IMU))
        run(src, model, parser, 0.3)
        self.assertGreaterEqual(model.received[p.TYPE_IMU_TEMP], 1)
        self.assertAlmostEqual(model.latest["temp"][0], 28.0, delta=1.5)

    def test_csv_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, model, parser = SimulatorSource(seed=4), DataModel(), p.PacketParser()
            model.start_recording(tmp)
            src.write(p.build_command(p.CMD_SET_STREAMS, p.STREAM_IMU))
            run(src, model, parser, 0.3)
            model.stop_recording()
            files = list(Path(tmp).rglob("imu.csv"))
            self.assertEqual(len(files), 1)
            lines = files[0].read_text().splitlines()
            self.assertEqual(lines[0].split(",")[0], "t_ms")
            self.assertEqual(len(lines) - 1, model.received[p.TYPE_IMU])


if __name__ == "__main__":
    unittest.main()
